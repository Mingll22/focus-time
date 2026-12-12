use std::{
    borrow::Cow,
    collections::BTreeSet,
    fmt::Write,
    sync::{Arc, LazyLock},
};

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use chrono::{DateTime, FixedOffset, SecondsFormat, Utc};
use rmcp::{
    ErrorData, RoleServer, ServerHandler,
    model::{
        CallToolRequestParams, CallToolResponse, CallToolResult, ContentBlock, JsonObject,
        ListToolsResult, PaginatedRequestParams, ProtocolVersion, ServerCapabilities, ServerConfig,
        Tool,
    },
    service::RequestContext,
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::{
    DAY_SECONDS, date, midnight,
    timeline::{
        Creation, Fields, Filter, ImageChange, ImageData, MAX_KEYWORD, Node, Timeline, blank,
    },
};

const INLINE_BYTES: usize = 8 * 1024 * 1024;
pub const MAX_REQUEST_BYTES: usize = 12 * 1024 * 1024;
const LIST: &str = "list_screenshot_timeline";
const NODE: &str = "update_screenshot_timeline_node";
const TAGS: &str = "manage_screenshot_tags";
const CREATE: &str = "create_screenshot_timeline_node";
const NOTE: &str = "update_screenshot_timeline_note";
const DELETE: &str = "delete_screenshot_timeline_node";
const LEGACY: [&str; 3] = [CREATE, NOTE, DELETE];
pub const VERSIONS: [&str; 3] = ["2025-11-25", "2025-06-18", "2025-03-26"];

static TOOLS: LazyLock<Vec<Tool>> = LazyLock::new(|| {
    serde_json::from_str(include_str!("mcp_tools.json"))
        .expect("MCP tool definitions must deserialize")
});

pub fn known_tool(name: &str) -> bool {
    TOOLS.iter().any(|tool| tool.name == name)
}

fn enabled(timeline: &Timeline, name: &str) -> Result<bool> {
    let pref = timeline.tool_enabled(name)?;
    if name == NODE && pref.is_none() {
        for legacy in LEGACY {
            if timeline.tool_enabled(legacy)? == Some(false) {
                return Ok(false);
            }
        }
    }
    if LEGACY.contains(&name) && timeline.tool_enabled(NODE)? == Some(false) {
        return Ok(false);
    }
    Ok(pref.unwrap_or(true))
}

pub fn preferences(timeline: &Timeline, url: &str) -> Result<Value> {
    let token = timeline.mcp_token()?;
    let tools = if token.is_some() {
        TOOLS[..3]
            .iter()
            .map(|tool| {
                let mut tool_json = serde_json::to_value(tool)?;
                tool_json["enabled"] = json!(enabled(timeline, &tool.name)?);
                Ok(tool_json)
            })
            .collect::<Result<Vec<_>>>()?
    } else {
        Vec::new()
    };
    Ok(json!({"enabled":token.is_some(),"url":format!("{url}/mcp"),"token":token,"tools":tools}))
}

#[derive(Clone)]
pub struct Mcp {
    pub timeline: Arc<Timeline>,
    pub origin: String,
}

impl ServerHandler for Mcp {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().build())
            .with_protocol_version(ProtocolVersion::V_2025_11_25)
    }

    fn supported_protocol_versions(&self) -> Cow<'static, [ProtocolVersion]> {
        static VERSIONS: [ProtocolVersion; 3] = [
            ProtocolVersion::V_2025_11_25,
            ProtocolVersion::V_2025_06_18,
            ProtocolVersion::V_2025_03_26,
        ];
        Cow::Borrowed(&VERSIONS)
    }

    async fn list_tools(
        &self,
        _: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> std::result::Result<ListToolsResult, ErrorData> {
        let timeline = self.timeline.clone();
        tokio::task::spawn_blocking(move || {
            let mut tools = Vec::new();
            for tool in &TOOLS[..3] {
                if enabled(&timeline, &tool.name).map_err(internal)? {
                    tools.push(tool.clone());
                }
            }
            let mut result = ListToolsResult::default();
            result.tools = tools;
            Ok(result)
        })
        .await
        .map_err(internal)?
    }

    async fn call_tool(
        &self,
        request: CallToolRequestParams,
        _: RequestContext<RoleServer>,
    ) -> std::result::Result<CallToolResponse, ErrorData> {
        let service = self.clone();
        tokio::task::spawn_blocking(move || {
            let name = request.name.as_ref();
            let Some(tool) = TOOLS.iter().find(|tool| tool.name == name) else {
                return Err(ErrorData::invalid_params("Unknown tool", None));
            };
            if !enabled(&service.timeline, name).map_err(internal)? {
                return Err(ErrorData::invalid_params("Tool is disabled", None));
            }
            let arguments = request.arguments.unwrap_or_default();
            let outcome =
                reject_unknown(&arguments, tool).and_then(|_| service.call(name, &arguments));
            let result = outcome.unwrap_or_else(|error| {
                CallToolResult::error(vec![ContentBlock::text(error.to_string())])
            });
            Ok(result.into())
        })
        .await
        .map_err(internal)?
    }
}

fn internal(_: impl std::fmt::Display) -> ErrorData {
    ErrorData::internal_error("读取本机 MCP 设置失败", None)
}

fn reject_unknown(arguments: &JsonObject, tool: &Tool) -> Result<()> {
    let fields = tool.input_schema["properties"]
        .as_object()
        .context("工具定义缺少 properties")?;
    ensure!(
        arguments.keys().all(|field| fields.contains_key(field)),
        "工具参数无效"
    );
    if let Some(required) = tool.input_schema.get("required").and_then(Value::as_array) {
        ensure!(
            required.iter().all(|field| field
                .as_str()
                .is_some_and(|field| arguments.contains_key(field))),
            "缺少必填工具参数"
        );
    }
    Ok(())
}

fn text<'a>(arguments: &'a JsonObject, key: &str) -> Result<Option<&'a str>> {
    arguments
        .get(key)
        .map(|value| value.as_str().with_context(|| format!("{key} 须为文本")))
        .transpose()
}

fn boolean(arguments: &JsonObject, key: &str) -> Result<Option<bool>> {
    arguments
        .get(key)
        .map(|value| value.as_bool().with_context(|| format!("{key} 须为布尔值")))
        .transpose()
}

fn integer(arguments: &JsonObject, key: &str, minimum: i64) -> Result<Option<i64>> {
    arguments
        .get(key)
        .map(|value| {
            value
                .as_i64()
                .filter(|value| *value >= minimum)
                .with_context(|| format!("{key} 须为有效整数"))
        })
        .transpose()
}

fn timestamp(input: &str) -> Result<f64> {
    let parsed = DateTime::parse_from_rfc3339(input).context("时间须为带时区的 RFC3339 格式")?;
    let seconds = parsed.timestamp() as f64 + f64::from(parsed.timestamp_subsec_nanos()) / 1e9;
    ensure!(
        (midnight(date("0001-01-01")?)..midnight(date("9999-12-31")?) + DAY_SECONDS)
            .contains(&seconds),
        "时间超出允许范围"
    );
    Ok(seconds)
}

fn iso_beijing(value: f64) -> Result<String> {
    let micros = (value * 1_000_000.0).round_ties_even() as i64;
    let date = DateTime::<Utc>::from_timestamp_micros(micros)
        .context("记录时间超出范围")?
        .with_timezone(&FixedOffset::east_opt(28_800).unwrap());
    let format = if micros % 1_000_000 == 0 {
        SecondsFormat::Secs
    } else {
        SecondsFormat::Micros
    };
    Ok(date.to_rfc3339_opts(format, false))
}

fn time_bounds(arguments: &JsonObject) -> Result<Option<(f64, f64, bool)>> {
    match (text(arguments, "start")?, text(arguments, "end")?) {
        (None, None) => Ok(None),
        (Some(first), Some(last)) if first.len() == 10 && last.len() == 10 => {
            let (first, last) = (date(first)?, date(last)?);
            ensure!(first <= last, "结束日期不能早于开始日期");
            Ok(Some((midnight(first), midnight(last) + DAY_SECONDS, false)))
        }
        (Some(first), Some(last)) if first.len() > 10 && last.len() > 10 => {
            Ok(Some((timestamp(first)?, timestamp(last)?, true)))
        }
        _ => anyhow::bail!("请成对提供同一格式的 start 和 end"),
    }
}

struct Upload {
    bytes: Vec<u8>,
    mime: String,
    name: String,
}

impl Upload {
    fn image(&self) -> ImageData<'_> {
        ImageData {
            bytes: &self.bytes,
            mime: &self.mime,
            name: &self.name,
        }
    }
}

fn decode(value: &Value) -> Result<Upload> {
    let data = value
        .as_object()
        .context("图片须包含受支持的 mimeType 和 Base64 data")?;
    ensure!(
        data.len() == 2,
        "图片须包含受支持的 mimeType 和 Base64 data"
    );
    let mime = text(data, "mimeType")?.context("缺少 mimeType")?;
    let suffix = match mime {
        "image/png" => "png",
        "image/jpeg" => "jpg",
        "image/gif" => "gif",
        "image/bmp" => "bmp",
        _ => anyhow::bail!("不支持的图片格式"),
    };
    let base64 = text(data, "data")?.context("缺少图片数据")?;
    ensure!(
        base64.len() <= INLINE_BYTES.div_ceil(3) * 4,
        "图片不能超过 8 MiB"
    );
    let bytes = STANDARD.decode(base64)?;
    ensure!(bytes.len() <= INLINE_BYTES, "图片不能超过 8 MiB");
    Ok(Upload {
        bytes,
        mime: mime.to_owned(),
        name: format!("图片.{suffix}"),
    })
}

fn ascii_json(value: Value) -> String {
    let mut output = String::new();
    for character in value.to_string().chars() {
        if character.is_ascii() && character != '\u{7f}' {
            output.push(character);
        } else {
            for unit in character.encode_utf16(&mut [0; 2]) {
                write!(output, "\\u{unit:04x}").unwrap();
            }
        }
    }
    output
}

fn retry_identity(
    note: &str,
    at: Option<f64>,
    image: Option<&Upload>,
    tags: Option<&[String]>,
    unread: Option<bool>,
) -> String {
    let mut parts = vec![
        json!(note),
        json!(at),
        json!(image.map(|image| &image.mime)),
    ];
    if tags.is_some_and(|tags| !tags.is_empty()) || unread.is_some() {
        let normalized: BTreeSet<_> = tags.into_iter().flatten().collect();
        parts.extend([json!(normalized), json!(unread)]);
    }
    let mut digest = Sha256::new();
    digest.update(ascii_json(json!(parts)).as_bytes());
    if let Some(image) = image {
        digest.update(&image.bytes);
    }
    format!("{:x}", digest.finalize())
}

impl Mcp {
    fn call(&self, tool: &str, arguments: &JsonObject) -> Result<CallToolResult> {
        match tool {
            LIST => self.list(arguments),
            NODE | CREATE | NOTE | DELETE => {
                self.mutate(tool, arguments).map(CallToolResult::structured)
            }
            TAGS => self.tags(arguments).map(CallToolResult::structured),
            _ => anyhow::bail!("找不到工具"),
        }
    }

    fn list(&self, arguments: &JsonObject) -> Result<CallToolResult> {
        let count = boolean(arguments, "count_only")?.unwrap_or(false);
        let notes = boolean(arguments, "notes_only")?.unwrap_or(false);
        let inline = boolean(arguments, "include_images")?.unwrap_or(false);
        let before = text(arguments, "before")?;
        ensure!(
            !(count && (inline || notes || before.is_some()) || notes && inline),
            "所选输出模式不能同时使用"
        );
        let maximum = if inline { 5 } else { 50 };
        let limit = integer(arguments, "limit", 1)?.unwrap_or(if inline { 5 } else { 20 });
        ensure!(limit <= maximum, "limit 超出允许范围");
        let keyword = text(arguments, "keyword")?;
        ensure!(
            keyword.is_none_or(|value| value.chars().count() <= MAX_KEYWORD),
            "关键词太长"
        );
        let page = self.timeline.list(Filter {
            before,
            limit: limit as usize,
            bounds: time_bounds(arguments)?,
            has_note: boolean(arguments, "has_note")?,
            unread: boolean(arguments, "unread")?,
            keyword,
            tag: text(arguments, "tag")?,
            sequence: integer(arguments, "sequence", 1)?,
            count_only: count,
            notes_only: notes,
            ..Filter::default()
        })?;
        if count {
            return Ok(CallToolResult::structured(page));
        }
        let mut output = Vec::new();
        let mut images = Vec::new();
        let mut inline_bytes = 0;
        for row in page["items"].as_array().context("时间轴结果格式无效")? {
            let mut item = json!({
                "sequence":row["sequence"], "created_at":iso_beijing(row["created_at"].as_f64().context("缺少创建时间")?)?,
                "note":row["note"],
            });
            if !notes {
                item["unread"] = row["unread"].clone();
                item["note_revision"] = row["note_revision"].clone();
                item["tags"] = json!(
                    row["tags"]
                        .as_array()
                        .context("缺少标签")?
                        .iter()
                        .map(|tag| &tag["name"])
                        .collect::<Vec<_>>()
                );
                item["image"] = Value::Null;
                if let Some(url) = row["url"].as_str() {
                    item["image"] =
                        json!({"name":row["name"],"url":format!("{}{url}",self.origin)});
                    if inline {
                        match self
                            .timeline
                            .image(row["id"].as_str().context("缺少节点 ID")?, None)
                        {
                            Ok((mime, bytes)) if inline_bytes + bytes.len() <= INLINE_BYTES => {
                                inline_bytes += bytes.len();
                                images.push(ContentBlock::image(STANDARD.encode(bytes), mime));
                                item["image"]["content_index"] = json!(images.len());
                            }
                            Ok(_) => item["image"]["error"] = json!("inline_size_limit"),
                            Err(_) => item["image"]["error"] = json!("unavailable"),
                        }
                    }
                }
            }
            output.push(item);
        }
        let mut result =
            CallToolResult::structured(json!({"items":output,"next_before":page["next_before"]}));
        result.content.extend(images);
        Ok(result)
    }

    fn mutate(&self, tool: &str, args: &JsonObject) -> Result<Value> {
        let sequence = integer(args, "sequence", 1)?;
        let note = text(args, "note")?;
        let unread = boolean(args, "unread")?;
        let tags: Option<Vec<String>> = args
            .get("tag_ids")
            .map(|value| serde_json::from_value(value.clone()))
            .transpose()?;
        let expected_revision = integer(args, "expected_note_revision", 0)?;
        let key = text(args, "idempotency_key")?;
        let created = text(args, "created_at")?;
        let supplied_image = args.get("image");
        ensure!(
            tool != CREATE || supplied_image != Some(&Value::Null),
            "图片须包含 mimeType 和 Base64 data"
        );
        let image = supplied_image
            .filter(|value| !value.is_null())
            .map(decode)
            .transpose()?;
        let fields = Fields {
            note,
            tags: tags.as_deref(),
            unread,
            expected_revision,
        };
        let node = if let Some(sequence) = sequence {
            ensure!(
                key.is_none() && created.is_none(),
                "created_at 和 idempotency_key 仅用于新建"
            );
            let node = self.timeline.by_sequence(sequence)?;
            let delete = tool == DELETE
                || (note.is_some_and(blank)
                    && tags.as_ref().is_some_and(Vec::is_empty)
                    && supplied_image == Some(&Value::Null));
            if delete {
                self.timeline.delete(&node.id, expected_revision)?;
                return Ok(json!({"sequence":sequence,"deleted":true}));
            }
            ensure!(
                note.is_some() || tags.is_some() || unread.is_some() || supplied_image.is_some(),
                "请提供至少一个要修改的字段"
            );
            let change = match (&image, supplied_image) {
                (Some(image), _) => ImageChange::Set(image.image()),
                (_, Some(Value::Null)) => ImageChange::Remove,
                _ => ImageChange::Keep,
            };
            self.timeline.update(&node.id, fields, change)?
        } else {
            ensure!(
                expected_revision.is_none(),
                "新建不使用 expected_note_revision"
            );
            let at = created.map(timestamp).transpose()?;
            if let Some(key) = key {
                ensure!(
                    !key.trim().is_empty()
                        && key.chars().count() <= 128
                        && !key.chars().any(|char| char < ' '),
                    "idempotency_key 须为 1 至 128 个字符的单行非空文本"
                );
            }
            let fingerprint = key.map(|_| {
                retry_identity(
                    note.unwrap_or(""),
                    at,
                    image.as_ref(),
                    tags.as_deref(),
                    unread,
                )
            });
            self.timeline.create(Creation {
                fields,
                image: image.as_ref().map(Upload::image),
                at,
                retry: key.zip(fingerprint.as_deref()),
                screenshot: false,
                editor: None,
                new_tag: None,
            })?
        };
        self.node_fields(&node, tool == NODE)
    }

    fn node_fields(&self, node: &Node, full: bool) -> Result<Value> {
        let mut result = json!({
            "sequence":node.sequence, "created_at":iso_beijing(node.created_at)?, "note":node.note,
            "note_revision":node.note_revision,
            "image":node.url.as_ref().map(|url| json!({"name":node.name,"url":format!("{}{url}",self.origin)})),
        });
        if full {
            result["unread"] = json!(node.unread);
            result["tags"] = json!(node.tags.iter().map(|tag| &tag.name).collect::<Vec<_>>());
            result["tag_ids"] = json!(node.tags.iter().map(|tag| &tag.id).collect::<Vec<_>>());
        }
        Ok(result)
    }

    fn tags(&self, arguments: &JsonObject) -> Result<Value> {
        let id = text(arguments, "id")?;
        let keyword = text(arguments, "keyword")?;
        let name = text(arguments, "name")?;
        let color = text(arguments, "color")?;
        if name.is_none() && color.is_none() {
            return Ok(json!({"items":self.timeline.tags(keyword.unwrap_or(""), id)?}));
        }
        ensure!(keyword.is_none(), "keyword 仅用于查询标签");
        if let Some(id) = id
            && name.is_some_and(|name| name.trim().is_empty())
            && color.is_none()
        {
            self.timeline.delete_tag(id)?;
            return Ok(json!({"id":id,"deleted":true}));
        }
        Ok(serde_json::to_value(
            self.timeline.save_tag(id, name, color)?,
        )?)
    }
}
