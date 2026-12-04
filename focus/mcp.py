"""Stateless MCP tools for the local screenshot timeline."""
import base64
import binascii
import json
import logging
import math
import re
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, localcontext

from .drafts import IMAGE_TYPES, MAX_NOTE_CHARS, MAX_TAG_CHARS, DraftDeleteError, DraftImageConflict, DraftImageMissing
from .tracker import TZ

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_INLINE_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 12 * 1024 * 1024
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TIMESTAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[Tt]([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]+))?([Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")
TOOL = {
    "name": "list_screenshot_timeline",
    "title": "读取截图时间轴",
    "description": "可按日期范围、编号、是否有备注、备注关键词和标签筛选，组合条件取交集。结果按时间倒序排列。用 limit 显式限制本页结果条数，普通查询最多 50 条，内联图片最多 5 条。",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "sequence": {"type": "integer", "minimum": 1, "description": "Exact record number."},
            "start": {"type": "string", "description": "Inclusive Beijing date or offset-aware RFC3339 timestamp; pair with end."},
            "end": {"type": "string", "description": "Inclusive Beijing date or offset-aware RFC3339 timestamp; pair with start."},
            "has_note": {"type": "boolean",
                         "description": "true 仅返回有非空白备注的记录，false 仅返回无备注或备注纯空白的记录。省略时不限。"},
            "keyword": {"type": "string", "maxLength": MAX_NOTE_CHARS,
                        "description": "搜索备注包含的文字，忽略关键词首尾空白和 ASCII 大小写。可与日期、编号及是否有备注组合。"},
            "tag": {"type": "string", "maxLength": MAX_TAG_CHARS, "description": "匹配包含该文字的任一标签名，忽略英文大小写与首尾空白。留空时查询全部标签和无标签记录。"},
            "before": {"type": "string", "description": "Cursor returned by a prior call with the same filters."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "本页最多返回多少条记录。默认 20 条，范围 1–50；include_images=true 时默认与上限均为 5。"},
            "include_images": {"type": "boolean", "default": False},
        },
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
}
CREATE = {
    "name": "create_screenshot_timeline_node", "title": "新建截图时间轴节点",
    "description": "新建备注或图片节点，可指定带时区的创建时间。",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "note": {"type": "string", "description": "备注文本，最多 2000 字符。"},
        "created_at": {"type": "string", "description": "带明确时区偏移的 RFC3339 时间；省略时使用当前时间。"},
        "image": {"type": "object", "additionalProperties": False, "required": ["mimeType", "data"],
                  "properties": {"mimeType": {"type": "string", "enum": list(IMAGE_TYPES)},
                                 "data": {"type": "string", "description": "图片原始字节的 Base64，最多 8 MiB。"}}},
    }},
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
}
UPDATE = {
    "name": "update_screenshot_timeline_note", "title": "修改时间轴备注",
    "description": "按编号完整替换备注；允许清空备注，图片保持不变。",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["sequence", "note"], "properties": {
        "sequence": {"type": "integer", "minimum": 1}, "note": {"type": "string", "maxLength": 2000},
    }},
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
}
DELETE = {
    "name": "delete_screenshot_timeline_node", "title": "删除时间轴节点",
    "description": "按编号永久删除记录及其受管图片。",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["sequence"],
                    "properties": {"sequence": {"type": "integer", "minimum": 1}}},
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
}
TOOLS = [TOOL, CREATE, UPDATE, DELETE]


def tool_enabled(settings, name):
    return settings.get(name, name == TOOL["name"])


def _timestamp(value):
    match = TIMESTAMP.fullmatch(value)
    if not match:
        raise ValueError("时间须为带时区的 RFC3339 时间")
    day, clock, fraction, offset = match.groups()
    moment = datetime.fromisoformat(day + "T" + clock + ("+00:00" if offset in ("Z", "z") else offset))
    delta = moment - datetime(1970, 1, 1, tzinfo=timezone.utc)
    with localcontext() as context:
        context.prec = max(30, len(fraction or "") + 20)
        return Decimal(delta.days * 86400 + delta.seconds) + Decimal("0." + (fraction or "0"))


def _float_boundary(value, *, lower):
    number = float(value)
    comparison = Decimal.from_float(number)
    if lower and comparison < value:
        return math.nextafter(number, math.inf)
    if not lower and comparison > value:
        return math.nextafter(number, -math.inf)
    return number


def _range(arguments):
    start, end = arguments.get("start"), arguments.get("end")
    if start is None and end is None:
        if "start" in arguments or "end" in arguments:
            raise ValueError("start 和 end 须同时提供")
        return {}
    if not isinstance(start, str) or not isinstance(end, str):
        raise ValueError("start 和 end 须同时提供")
    if DATE.fullmatch(start) and DATE.fullmatch(end):
        return {"start": start, "end": end}
    if not TIMESTAMP.fullmatch(start) or not TIMESTAMP.fullmatch(end):
        raise ValueError("start 和 end 须均为日期或带时区的 RFC3339 时间")
    try:
        first = _timestamp(start)
        last = _timestamp(end)
        if last < first:
            raise ValueError("结束时间不能早于开始时间")
        return {"timestamp_start": _float_boundary(first, lower=True),
                "timestamp_end": _float_boundary(last, lower=False)}
    except (OverflowError, OSError) as exc:
        raise ValueError("日期范围无效") from exc


def list_timeline(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) - TOOL["inputSchema"]["properties"].keys():
        raise ValueError("工具参数无效")
    sequence = arguments.get("sequence")
    if "sequence" in arguments:
        sequence = _sequence(sequence)
    keyword = arguments.get("keyword", "")
    if not isinstance(keyword, str) or len(keyword) > MAX_NOTE_CHARS:
        raise ValueError(f"keyword 须为不超过 {MAX_NOTE_CHARS} 个字符的文本")
    tag = arguments.get("tag", "")
    if not isinstance(tag, str):
        raise ValueError("tag 须为文本")
    has_note = arguments.get("has_note")
    if "has_note" in arguments and type(has_note) is not bool:
        raise ValueError("has_note 须为布尔值")
    include_images = arguments.get("include_images", False)
    if type(include_images) is not bool:
        raise ValueError("include_images 须为布尔值")
    limit = arguments.get("limit", 5 if include_images else 20)
    if type(limit) is not int or not 1 <= limit <= (5 if include_images else 50):
        raise ValueError("limit 超出允许范围")
    before = arguments.get("before")
    if "before" in arguments and not isinstance(before, str):
        raise ValueError("before 须为分页游标")
    result = drafts.timeline(before=before, limit=limit, sequence=sequence, q=keyword, has_note=has_note, tag=tag,
                             **_range(arguments))
    contents = []
    used = 0
    items = []
    for row in result["items"]:
        image = None
        if row["url"] is not None:
            image = {"name": row["name"], "url": url + row["url"]}
            if include_images:
                try:
                    data, mime = drafts.read_image(row["id"])
                    if used + len(data) > MAX_INLINE_BYTES:
                        image["error"] = "inline_size_limit"
                    else:
                        used += len(data)
                        image["content_index"] = len(contents) + 1
                        contents.append({"type": "image", "data": base64.b64encode(data).decode("ascii"), "mimeType": mime})
                except (DraftImageMissing, OSError):
                    image["error"] = "unavailable"
        items.append({"sequence": row["sequence"], "created_at": datetime.fromtimestamp(row["created_at"], TZ).isoformat(),
                      "note": row["note"], "image": image, "tags": [tag["name"] for tag in row["tags"]]})
    structured = {"items": items, "next_before": result["next_before"]}
    return {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}] + contents,
            "structuredContent": structured}


def _sequence(value):
    if type(value) is not int or not 1 <= value <= 9223372036854775807:
        raise ValueError("sequence 须为正整数")
    return value


def _node_result(node, url):
    item = {"sequence": node["sequence"], "created_at": datetime.fromtimestamp(node["created_at"], TZ).isoformat(),
            "note": node["note"], "image": None if node["url"] is None else {"name": node["name"], "url": url + node["url"]}}
    return {"content": [{"type": "text", "text": json.dumps(item, ensure_ascii=False)}], "structuredContent": item}


def create_timeline_node(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) - {"note", "created_at", "image"}:
        raise ValueError("工具参数无效")
    note = arguments.get("note", "")
    if not isinstance(note, str):
        raise ValueError("备注须为文本")
    created_at = None
    if "created_at" in arguments:
        if not isinstance(arguments["created_at"], str):
            raise ValueError("创建时间须为带时区的 RFC3339 时间")
        try:
            created_at = float(_timestamp(arguments["created_at"]))
            datetime.fromtimestamp(created_at, TZ)
        except (OverflowError, OSError) as exc:
            raise ValueError("创建时间无效") from exc
    if "image" not in arguments:
        node = drafts.create_note(note, created_at=created_at)
    else:
        image = arguments["image"]
        if (not isinstance(image, dict) or set(image) != {"mimeType", "data"}
                or not isinstance(image["mimeType"], str) or image["mimeType"] not in IMAGE_TYPES
                or not isinstance(image["data"], str)):
            raise ValueError("图片须包含受支持的 mimeType 和 Base64 data")
        if len(image["data"]) > ((MAX_INLINE_BYTES + 2) // 3) * 4:
            raise ValueError("图片超过 8 MiB 限制")
        try:
            data = base64.b64decode(image["data"], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("图片 Base64 无效") from exc
        if len(data) > MAX_INLINE_BYTES:
            raise ValueError("图片超过 8 MiB 限制")
        mime = image["mimeType"]
        node = drafts.import_bytes(data, "图片" + IMAGE_TYPES[mime], mime, note=note, created_at=created_at)
    return _node_result(node, url)


def update_timeline_note(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) != {"sequence", "note"}:
        raise ValueError("工具参数无效")
    node_id = drafts.node_id_for_sequence(_sequence(arguments["sequence"]))
    return _node_result(drafts.update_note(node_id, arguments["note"]), url)


def delete_timeline_node(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) != {"sequence"}:
        raise ValueError("工具参数无效")
    sequence = _sequence(arguments["sequence"])
    drafts.delete(drafts.node_id_for_sequence(sequence, include_deleting=True))
    result = {"sequence": sequence, "deleted": True}
    return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}], "structuredContent": result}


HANDLERS = {TOOL["name"]: list_timeline, CREATE["name"]: create_timeline_node,
            UPDATE["name"]: update_timeline_note, DELETE["name"]: delete_timeline_node}


def handle(message, drafts, url):
    """Return (HTTP status, JSON-RPC response or None)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    request_id = message.get("id")
    if "id" in message and (type(request_id) not in (str, int) or request_id is None):
        return 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = message.get("method")
    if not isinstance(method, str):
        if "id" in message and ("result" in message or "error" in message):
            return 202, None
        return 400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in message:
        return 202, None
    response = {"jsonrpc": "2.0", "id": request_id}
    params = message.get("params", {})
    if not isinstance(params, dict):
        response["error"] = {"code": -32602, "message": "Invalid params"}
    elif method == "initialize":
        version = params.get("protocolVersion")
        if not isinstance(version, str) or not isinstance(params.get("capabilities"), dict) or not isinstance(params.get("clientInfo"), dict):
            response["error"] = {"code": -32602, "message": "Invalid initialization parameters"}
        else:
            response["result"] = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                                  "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "focus-time", "version": "1.0.0"}}
    elif method == "ping":
        response["result"] = {}
    elif method == "tools/list":
        settings = drafts.mcp_tool_settings()
        response["result"] = {"tools": [tool for tool in TOOLS if tool_enabled(settings, tool["name"])]}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in HANDLERS or not tool_enabled(drafts.mcp_tool_settings(), name):
            response["error"] = {"code": -32602, "message": "Unknown tool"}
        else:
            try:
                response["result"] = HANDLERS[name](drafts, params.get("arguments", {}), url)
            except (ValueError, TypeError, DraftImageMissing, DraftImageConflict, DraftDeleteError) as exc:
                response["result"] = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            except (OSError, sqlite3.Error):
                logging.exception("MCP 时间轴操作失败")
                response["result"] = {"content": [{"type": "text", "text": "操作失败，请查看本机服务日志"}], "isError": True}
    else:
        response["error"] = {"code": -32601, "message": "Method not found"}
    return 200, response
