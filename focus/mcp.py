"""Stateless, read-only MCP tool for the local screenshot timeline."""
import base64
import json
import math
import re
from datetime import datetime, timezone
from decimal import Decimal, localcontext

from .drafts import DraftImageMissing
from .tracker import TZ

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_INLINE_BYTES = 8 * 1024 * 1024
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TIMESTAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[Tt]([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]+))?([Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")
TOOL = {
    "name": "list_screenshot_timeline",
    "title": "读取截图时间轴",
    "description": "按编号或时间范围读取截图和备注，可附带图片，按时间倒序排列。",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "sequence": {"type": "integer", "minimum": 1, "description": "Exact record number."},
            "start": {"type": "string", "description": "Inclusive Beijing date or offset-aware RFC3339 timestamp; pair with end."},
            "end": {"type": "string", "description": "Inclusive Beijing date or offset-aware RFC3339 timestamp; pair with start."},
            "before": {"type": "string", "description": "Cursor returned by a prior call with the same filters."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Default 20, or 5 when including images; maximum 5 with images."},
            "include_images": {"type": "boolean", "default": False},
        },
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
}
TOOLS = [TOOL]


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
    if not isinstance(arguments, dict) or set(arguments) - {"sequence", "start", "end", "before", "limit", "include_images"}:
        raise ValueError("工具参数无效")
    sequence = arguments.get("sequence")
    if "sequence" in arguments and (type(sequence) is not int or sequence < 1 or sequence > 9223372036854775807):
        raise ValueError("sequence 须为正整数")
    include_images = arguments.get("include_images", False)
    if type(include_images) is not bool:
        raise ValueError("include_images 须为布尔值")
    limit = arguments.get("limit", 5 if include_images else 20)
    if type(limit) is not int or not 1 <= limit <= (5 if include_images else 50):
        raise ValueError("limit 超出允许范围")
    before = arguments.get("before")
    if "before" in arguments and not isinstance(before, str):
        raise ValueError("before 须为分页游标")
    result = drafts.timeline(before=before, limit=limit, sequence=sequence, **_range(arguments))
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
                      "note": row["note"], "image": image})
    structured = {"items": items, "next_before": result["next_before"]}
    return {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}] + contents,
            "structuredContent": structured}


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
        response["result"] = {"tools": [tool for tool in TOOLS if settings.get(tool["name"], True)]}
    elif method == "tools/call":
        if params.get("name") != TOOL["name"] or not drafts.mcp_tool_settings().get(TOOL["name"], True):
            response["error"] = {"code": -32602, "message": "Unknown tool"}
        else:
            try:
                response["result"] = list_timeline(drafts, params.get("arguments", {}), url)
            except (ValueError, TypeError) as exc:
                response["result"] = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        response["error"] = {"code": -32601, "message": "Method not found"}
    return 200, response
