"""Stateless MCP tools for the local screenshot timeline."""
import base64
import binascii
import hashlib
import json
import logging
import math
import re
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, localcontext

from .drafts import (
    IMAGE_TYPES, MAX_KEYWORD_CHARS, MAX_NOTE_CHARS, MAX_TAG_CHARS, TAG_COLOR_PATTERN,
    DraftDeleteError, DraftImageConflict, DraftImageMissing, DraftNoteConflict,
)
from .tracker import TZ

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_INLINE_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 12 * 1024 * 1024
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
TIMESTAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[Tt]([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]+))?([Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")
MAX_IDEMPOTENCY_KEY_CHARS = 128
SQLITE_MAX_INT = 9223372036854775807
_NOTE_FIELDS = {
    "sequence": {"type": "integer", "minimum": 1},
    "created_at": {"type": "string", "format": "date-time"},
    "note": {"type": "string"},
}
_IMAGE_FIELD = {
    "type": ["object", "null"], "additionalProperties": False, "required": ["name", "url"],
    "properties": {
        "name": {"type": "string"}, "url": {"type": "string", "format": "uri"},
        "content_index": {"type": "integer", "minimum": 1},
        "error": {"type": "string", "enum": ["inline_size_limit", "unavailable"]},
    },
}
_MUTATION_FIELDS = {**_NOTE_FIELDS, "image": _IMAGE_FIELD, "note_revision": {"type": "integer", "minimum": 0}}
_FULL_FIELDS = {**_MUTATION_FIELDS, "tags": {"type": "array", "items": {"type": "string"}},
                "unread": {"type": "boolean"}}
_TAG_ID = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
_TAG_COLOR = {"type": "string", "pattern": TAG_COLOR_PATTERN}
_TAG_FIELDS = {"id": _TAG_ID, "name": {"type": "string", "maxLength": MAX_TAG_CHARS}, "color": _TAG_COLOR}
_TAG_IDS = {"type": "array", "items": _TAG_ID}
_DELETED = {"type": "boolean", "const": True}


def _object_schema(fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


_PAGE_FIELDS = {
    "items": {"type": "array", "items": {"oneOf": [_object_schema(_NOTE_FIELDS), _object_schema(_FULL_FIELDS)]}},
    "next_before": {"type": ["string", "null"]},
}
_COUNT_FIELDS = {"count": {"type": "integer", "minimum": 0}}
TOOL = {
    "name": "list_screenshot_timeline",
    "title": "读取截图时间轴",
    "description": "可按日期范围、编号、是否有备注、备注关键词、涂鸦文字和标签筛选，组合条件取交集。结果按时间倒序排列。用 limit 显式限制本页结果条数，普通查询最多 50 条，内联图片最多 5 条。统计用 count_only，整理备注用 notes_only。",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "sequence": {"type": "integer", "minimum": 1, "description": "Exact record number."},
            "start": {"type": "string", "description": "Inclusive Beijing date or offset-aware RFC3339 timestamp; pair with end."},
            "end": {"type": "string", "description": "Inclusive Beijing date or offset-aware RFC3339 timestamp; pair with start."},
            "has_note": {"type": "boolean",
                         "description": "true 仅返回有非空白备注的记录，false 仅返回无备注或备注纯空白的记录。省略时不限。"},
            "unread": {"type": "boolean", "description": "筛选未读或已读节点。省略时不限。"},
            "keyword": {"type": "string", "maxLength": MAX_KEYWORD_CHARS,
                        "description": "匹配备注或任一文本涂鸦包含的文字，忽略关键词首尾空白和 ASCII 大小写。可与日期、编号及是否有备注组合。"},
            "tag": {"type": "string", "maxLength": MAX_TAG_CHARS, "description": "匹配包含该文字的任一标签名，忽略英文大小写与首尾空白。留空时查询全部标签和无标签记录。"},
            "before": {"type": "string", "description": "Cursor returned by a prior call with the same filters."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "本页最多返回多少条记录。默认 20 条，范围 1–50；include_images=true 时默认与上限均为 5。"},
            "include_images": {"type": "boolean", "default": False},
            "count_only": {"type": "boolean", "default": False,
                           "description": "只返回符合筛选的总数，忽略 limit；请省略 before 且关闭 notes_only 和 include_images。"},
            "notes_only": {"type": "boolean", "default": False,
                           "description": "每条仅返回 sequence、created_at 和 note，可分页；请关闭 include_images。"},
        },
    },
    "outputSchema": {"type": "object", "oneOf": [_object_schema(_PAGE_FIELDS), _object_schema(_COUNT_FIELDS)]},
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
}
CREATE = {
    "name": "create_screenshot_timeline_node", "title": "新建截图时间轴节点",
    "description": "新建备注或图片节点，可指定带时区的创建时间。",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "note": {"type": "string", "maxLength": MAX_NOTE_CHARS,
                 "description": f"备注文本，最多 {MAX_NOTE_CHARS:,} 字符。"},
        "created_at": {"type": "string", "description": "带明确时区偏移的 RFC3339 时间；省略时使用当前时间。"},
        "idempotency_key": {"type": "string", "minLength": 1, "maxLength": MAX_IDEMPOTENCY_KEY_CHARS,
                            "description": "为一次新建生成唯一键；只在以相同内容重试该请求时复用。"},
        "image": {"type": "object", "additionalProperties": False, "required": ["mimeType", "data"],
                  "properties": {"mimeType": {"type": "string", "enum": list(IMAGE_TYPES)},
                                 "data": {"type": "string", "description": "图片原始字节的 Base64，最多 8 MiB。"}}},
    }},
    "outputSchema": _object_schema(_MUTATION_FIELDS),
    "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
}
UPDATE = {
    "name": "update_screenshot_timeline_note", "title": "修改时间轴备注",
    "description": "按编号完整替换备注。可提供读取到的 expected_note_revision 以防止覆盖新修改。",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["sequence", "note"], "properties": {
        "sequence": {"type": "integer", "minimum": 1}, "note": {"type": "string", "maxLength": MAX_NOTE_CHARS},
        "expected_note_revision": {"type": "integer", "minimum": 0,
                                   "description": "普通列表或上次写入返回的 note_revision。版本不一致时拒绝修改。"},
    }},
    "outputSchema": _object_schema(_MUTATION_FIELDS),
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
}
DELETE = {
    "name": "delete_screenshot_timeline_node", "title": "删除时间轴节点",
    "description": "按编号永久删除记录及其受管图片。",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["sequence"],
                    "properties": {"sequence": {"type": "integer", "minimum": 1}}},
    "outputSchema": _object_schema({"sequence": _NOTE_FIELDS["sequence"], "deleted": {"type": "boolean", "const": True}}),
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
}
NODE = {
    "name": "update_screenshot_timeline_node", "title": "更新时间轴节点",
    "description": "新建、更新或删除记录。省略 sequence 时新建；带序号仅修改传入字段。只有同时明确传空备注、空标签和空图片才删除整个节点。",
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            **CREATE["inputSchema"]["properties"], **UPDATE["inputSchema"]["properties"],
            "image": {"anyOf": [CREATE["inputSchema"]["properties"]["image"], {"type": "null"}],
                      "description": "完整替换受管图片，传 null 移除；省略保持当前图片。"},
            "tag_ids": {**_TAG_IDS, "description": "提交完整标签编号集合。传 [] 清空标签，省略保持现有标签。"},
            "unread": {"type": "boolean", "description": "true 标记未读，false 标记已读。"},
        },
    },
    "outputSchema": {"type": "object", "oneOf": [
        _object_schema({**_FULL_FIELDS, "tag_ids": _TAG_IDS}),
        DELETE["outputSchema"],
    ]},
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False},
}
TAGS = {
    "name": "manage_screenshot_tags", "title": "管理截图时间轴标签",
    "description": "省略 name 和 color 时查询标签。提供 name 且无 id 时新建标签，带 id 时修改名称或颜色，带 id 且只提供空名称时删除标签和关联。",
    "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "id": _TAG_ID, "name": _TAG_FIELDS["name"], "color": _TAG_COLOR,
        "keyword": {"type": "string", "maxLength": MAX_TAG_CHARS, "description": "按标签名子串查询，留空查询全部。"},
    }},
    "outputSchema": {"type": "object", "oneOf": [
        _object_schema({"items": {"type": "array", "items": _object_schema(_TAG_FIELDS)}}),
        _object_schema(_TAG_FIELDS),
        _object_schema({"id": _TAG_ID, "deleted": _DELETED}),
    ]},
    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False},
}
TOOLS = [TOOL, NODE, TAGS]
_LEGACY_NODE_NAMES = {tool["name"] for tool in (CREATE, UPDATE, DELETE)}


def tool_enabled(settings, name):
    if name == NODE["name"] and name not in settings:
        return all(settings.get(legacy, True) for legacy in _LEGACY_NODE_NAMES)
    if name in _LEGACY_NODE_NAMES and not settings.get(NODE["name"], True):
        return False
    return settings.get(name, True)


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


def _flag(arguments, name, default=False):
    value = arguments.get(name, default)
    if name in arguments and type(value) is not bool:
        raise ValueError(f"{name} 须为布尔值")
    return value


def _tool_result(structured, extra_content=()):
    return {"content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}] + list(extra_content),
            "structuredContent": structured}


def _note_fields(node):
    return {"sequence": node["sequence"], "created_at": datetime.fromtimestamp(node["created_at"], TZ).isoformat(),
            "note": node["note"]}


def list_timeline(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) - TOOL["inputSchema"]["properties"].keys():
        raise ValueError("工具参数无效")
    sequence = arguments.get("sequence")
    if "sequence" in arguments:
        sequence = _sequence(sequence)
    keyword = arguments.get("keyword", "")
    if not isinstance(keyword, str) or len(keyword) > MAX_KEYWORD_CHARS:
        raise ValueError(f"keyword 须为不超过 {MAX_KEYWORD_CHARS} 个字符的文本")
    tag = arguments.get("tag", "")
    if not isinstance(tag, str):
        raise ValueError("tag 须为文本")
    has_note = _flag(arguments, "has_note", None)
    include_images = _flag(arguments, "include_images")
    count_only = _flag(arguments, "count_only")
    notes_only = _flag(arguments, "notes_only")
    if count_only and (notes_only or include_images or "before" in arguments):
        raise ValueError("count_only 统计全部匹配记录，不能与 notes_only、include_images 或 before 一起使用")
    if notes_only and include_images:
        raise ValueError("notes_only 不能与 include_images 一起使用")
    limit = arguments.get("limit", 5 if include_images else 20)
    if type(limit) is not int or not 1 <= limit <= (5 if include_images else 50):
        raise ValueError("limit 超出允许范围")
    before = arguments.get("before")
    if "before" in arguments and not isinstance(before, str):
        raise ValueError("before 须为分页游标")
    result = drafts.timeline(before=before, limit=limit, sequence=sequence, q=keyword, has_note=has_note, tag=tag,
                             unread=_flag(arguments, "unread", None),
                             count_only=count_only, notes_only=notes_only, **_range(arguments))
    if count_only:
        return _tool_result(result)
    if notes_only:
        return _tool_result({"items": [_note_fields(row) for row in result["items"]], "next_before": result["next_before"]})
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
        items.append({**_note_fields(row), "image": image, "note_revision": row["note_revision"],
                      "unread": row["unread"], "tags": [tag["name"] for tag in row["tags"]]})
    return _tool_result({"items": items, "next_before": result["next_before"]}, contents)


def _sequence(value):
    if type(value) is not int or not 1 <= value <= SQLITE_MAX_INT:
        raise ValueError("sequence 须为正整数")
    return value


def _node_fields(node, url):
    image = None if node["url"] is None else {"name": node["name"], "url": url + node["url"]}
    return {**_note_fields(node), "note_revision": node["note_revision"], "image": image}


def _creation_key(arguments):
    if "idempotency_key" not in arguments:
        return None
    key = arguments["idempotency_key"]
    if (not isinstance(key, str) or not key.strip() or len(key) > MAX_IDEMPOTENCY_KEY_CHARS
            or any(ord(char) < 32 for char in key)):
        raise ValueError(f"idempotency_key 须为 1 至 {MAX_IDEMPOTENCY_KEY_CHARS} 个字符的单行非空文本")
    return key


def _creation_identity(key, note, created_at, mime=None, data=b"", *, tag_ids=None, unread=None):
    if key is None:
        return None
    fields = [note, created_at, mime]
    # Existing keys with the original set of fields keep the same fingerprint after upgrading.
    if tag_ids or unread is not None:
        fields.extend([sorted(set(tag_ids or [])), unread])
    digest = hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode("utf-8"))
    digest.update(data)
    return key, digest.hexdigest()


def _decode_image(image):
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
    return data, image["mimeType"]


def _create_node(drafts, arguments, *, tag_ids=None, unread=None):
    note = arguments.get("note", "")
    if not isinstance(note, str) or len(note) > MAX_NOTE_CHARS:
        raise ValueError(f"备注须为不超过 {MAX_NOTE_CHARS} 个字符的文本")
    key = _creation_key(arguments)
    created_at = None
    if "created_at" in arguments:
        if not isinstance(arguments["created_at"], str):
            raise ValueError("创建时间须为带时区的 RFC3339 时间")
        try:
            created_at = float(_timestamp(arguments["created_at"]))
            datetime.fromtimestamp(created_at, TZ)
        except (OverflowError, OSError) as exc:
            raise ValueError("创建时间无效") from exc
    options = {}
    if tag_ids is not None:
        options["tag_ids"] = tag_ids
    if unread is not None:
        options["unread"] = unread
    if arguments.get("image") is None:
        if key is not None:
            options["idempotency"] = _creation_identity(key, note, created_at, tag_ids=tag_ids, unread=unread)
        return drafts.create_note(note, created_at=created_at, **options)
    data, mime = _decode_image(arguments["image"])
    return drafts.import_bytes(data, "图片" + IMAGE_TYPES[mime], mime, note=note, created_at=created_at,
                               idempotency=_creation_identity(key, note, created_at, mime, data,
                                                              tag_ids=tag_ids, unread=unread), **options)


def create_timeline_node(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) - CREATE["inputSchema"]["properties"].keys():
        raise ValueError("工具参数无效")
    if "image" in arguments and arguments["image"] is None:
        raise ValueError("图片须包含受支持的 mimeType 和 Base64 data")
    return _tool_result(_node_fields(_create_node(drafts, arguments), url))


def _revision(arguments):
    revision = arguments.get("expected_note_revision")
    if "expected_note_revision" in arguments and (type(revision) is not int or not 0 <= revision <= SQLITE_MAX_INT):
        raise ValueError("expected_note_revision 须为非负整数")
    return revision


def update_timeline_node(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) - NODE["inputSchema"]["properties"].keys():
        raise ValueError("工具参数无效")
    note, tag_ids, image = arguments.get("note"), arguments.get("tag_ids"), arguments.get("image")
    if "note" in arguments and (not isinstance(note, str) or len(note) > MAX_NOTE_CHARS):
        raise ValueError(f"备注须为不超过 {MAX_NOTE_CHARS} 个字符的文本")
    if "tag_ids" in arguments and (not isinstance(tag_ids, list) or any(
            not isinstance(tag, str) or not re.fullmatch(_TAG_ID["pattern"], tag) for tag in tag_ids
    )):
        raise ValueError("tag_ids 须为有效的标签编号列表")
    unread = _flag(arguments, "unread", None)
    if "sequence" not in arguments:
        if "expected_note_revision" in arguments:
            raise ValueError("新建不使用 expected_note_revision")
        node = _create_node(drafts, arguments, tag_ids=tag_ids, unread=unread)
    else:
        sequence = _sequence(arguments["sequence"])
        revision = _revision(arguments)
        if {"created_at", "idempotency_key"} & arguments.keys():
            raise ValueError("created_at 和 idempotency_key 仅用于新建")
        if not {"note", "tag_ids", "image", "unread"} & arguments.keys():
            raise ValueError("请提供至少一个要修改的字段")
        delete_requested = (
            {"note", "tag_ids", "image"} <= arguments.keys() and not note.strip() and not tag_ids and image is None
        )
        node_id = drafts.node_id_for_sequence(sequence, include_deleting=delete_requested)
        if delete_requested:
            drafts.delete(node_id, expected_revision=revision)
            return _tool_result({"sequence": sequence, "deleted": True})
        image_change = arguments.get("image", ...) if image is None else _decode_image(image)
        node = drafts.update_node(node_id, note=note, tag_ids=tag_ids, unread=unread,
                                  expected_revision=revision, image=image_change)
    return _tool_result({**_node_fields(node, url), "unread": node["unread"], "tags": [tag["name"] for tag in node["tags"]],
                         "tag_ids": [tag["id"] for tag in node["tags"]]})


def manage_tags(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) - TAGS["inputSchema"]["properties"].keys():
        raise ValueError("工具参数无效")
    tag_id = arguments.get("id")
    if "id" in arguments and (not isinstance(tag_id, str) or not re.fullmatch(_TAG_ID["pattern"], tag_id)):
        raise ValueError("标签编号无效")
    if "name" not in arguments and "color" not in arguments:
        return _tool_result({"items": drafts.list_tags(keyword=arguments.get("keyword", ""), tag_id=tag_id)})
    if "keyword" in arguments:
        raise ValueError("keyword 仅用于查询标签")
    name, color = arguments.get("name"), arguments.get("color")
    if "name" in arguments and (not isinstance(name, str) or len(name) > MAX_TAG_CHARS):
        raise ValueError(f"标签名称须为不超过 {MAX_TAG_CHARS} 个字符的文本")
    if "color" in arguments and not isinstance(color, str):
        raise ValueError("标签颜色须为 #RRGGBB 格式")
    if tag_id is not None and name is not None and not name.strip() and "color" not in arguments:
        drafts.delete_tag(tag_id)
        return _tool_result({"id": tag_id, "deleted": True})
    return _tool_result(drafts.save_tag(name, tag_id, color=color))


def update_timeline_note(drafts, arguments, url):
    required = {"sequence", "note"}
    if (not isinstance(arguments, dict) or not required.issubset(arguments)
            or set(arguments) - UPDATE["inputSchema"]["properties"].keys()):
        raise ValueError("工具参数无效")
    revision = _revision(arguments)
    node_id = drafts.node_id_for_sequence(_sequence(arguments["sequence"]))
    return _tool_result(_node_fields(drafts.update_note(node_id, arguments["note"], expected_revision=revision), url))


def delete_timeline_node(drafts, arguments, url):
    if not isinstance(arguments, dict) or set(arguments) != {"sequence"}:
        raise ValueError("工具参数无效")
    sequence = _sequence(arguments["sequence"])
    drafts.delete(drafts.node_id_for_sequence(sequence, include_deleting=True))
    return _tool_result({"sequence": sequence, "deleted": True})


HANDLERS = {TOOL["name"]: list_timeline, NODE["name"]: update_timeline_node, TAGS["name"]: manage_tags,
            CREATE["name"]: create_timeline_node, UPDATE["name"]: update_timeline_note, DELETE["name"]: delete_timeline_node}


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
            settings = drafts.mcp_tool_settings()
            instructions = ["Focus Time 提供本机截图时间轴。"]
            if tool_enabled(settings, TOOL["name"]):
                instructions.append(
                    "可按日期、编号、备注或涂鸦文字的关键词和标签查询。有总结时间轴备注的请求时，"
                    "优先读取 has_note=true、notes_only=true 的记录，并按 next_before 分页。只统计数量时使用 count_only。"
                )
            if tool_enabled(settings, NODE["name"]):
                instructions.append("用户要求保存总结时，可用「更新时间轴节点」新建备注；使用同一个 idempotency_key 重试同一次写入。")
            response["result"] = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                                  "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "focus-time", "version": "1.0.0"},
                                  "instructions": "".join(instructions)}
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
            except (ValueError, TypeError, DraftImageMissing, DraftImageConflict, DraftDeleteError, DraftNoteConflict) as exc:
                response["result"] = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            except (OSError, sqlite3.Error):
                logging.exception("MCP 时间轴操作失败")
                response["result"] = {"content": [{"type": "text", "text": "操作失败，请查看本机服务日志"}], "isError": True}
    else:
        response["error"] = {"code": -32601, "message": "Method not found"}
    return 200, response
