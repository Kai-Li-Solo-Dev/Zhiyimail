use std::collections::BTreeMap;
use std::io::{self, Read, Write};
use std::process;

#[allow(dead_code)]
#[path = "../rust_units/core_verdict/core_verdict.rs"]
mod core_verdict;
#[allow(dead_code)]
#[path = "../rust_units/mail_triage/mail_triage.rs"]
mod mail_triage;

// ============================================================================
// Pure-std Recursive-Descent JSON Parser & Serializer
// ============================================================================

#[derive(Debug, Clone)]
enum JsonValue {
    Null,
    Bool(bool),
    Number(String),
    String(String),
    Array(Vec<JsonValue>),
    Object(BTreeMap<String, JsonValue>),
}

struct JsonParser<'a> {
    bytes: &'a [u8],
    pos: usize,
}

impl<'a> JsonParser<'a> {
    fn new(input: &'a str) -> Self {
        Self {
            bytes: input.as_bytes(),
            pos: 0,
        }
    }

    fn parse(mut self) -> Result<JsonValue, String> {
        self.skip_ws();
        let val = self.parse_value()?;
        self.skip_ws();
        if self.pos != self.bytes.len() {
            return Err(format!("trailing characters at byte {}", self.pos));
        }
        Ok(val)
    }

    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }

    fn next_byte(&mut self) -> Option<u8> {
        let b = self.bytes.get(self.pos).copied()?;
        self.pos += 1;
        Some(b)
    }

    fn skip_ws(&mut self) {
        while let Some(b) = self.peek() {
            if matches!(b, b' ' | b'\t' | b'\n' | b'\r') {
                self.pos += 1;
            } else {
                break;
            }
        }
    }

    fn parse_value(&mut self) -> Result<JsonValue, String> {
        self.skip_ws();
        match self.peek() {
            Some(b'"') => self.parse_string().map(JsonValue::String),
            Some(b'{') => self.parse_object(),
            Some(b'[') => self.parse_array(),
            Some(b't') => self.parse_literal(b"true", JsonValue::Bool(true)),
            Some(b'f') => self.parse_literal(b"false", JsonValue::Bool(false)),
            Some(b'n') => self.parse_literal(b"null", JsonValue::Null),
            Some(b'-') | Some(b'0'..=b'9') => self.parse_number(),
            Some(other) => Err(format!(
                "unexpected byte 0x{:02x} at position {}",
                other, self.pos
            )),
            None => Err("unexpected end of JSON input".to_string()),
        }
    }

    fn parse_literal(&mut self, expected: &[u8], value: JsonValue) -> Result<JsonValue, String> {
        let end = self.pos.saturating_add(expected.len());
        match self.bytes.get(self.pos..end) {
            Some(slice) if slice == expected => {
                self.pos = end;
                Ok(value)
            }
            _ => Err(format!("invalid literal at byte {}", self.pos)),
        }
    }

    fn parse_hex4(&mut self) -> Result<u16, String> {
        let mut val: u16 = 0;
        for _ in 0..4 {
            let b = self
                .next_byte()
                .ok_or_else(|| "unexpected EOF in \\u escape".to_string())?;
            let digit = match b {
                b'0'..=b'9' => (b - b'0') as u16,
                b'a'..=b'f' => (b - b'a' + 10) as u16,
                b'A'..=b'F' => (b - b'A' + 10) as u16,
                _ => {
                    return Err(format!(
                        "invalid hex digit 0x{:02x} in \\u escape at byte {}",
                        b, self.pos
                    ))
                }
            };
            val = (val << 4) | digit;
        }
        Ok(val)
    }

    fn parse_string(&mut self) -> Result<String, String> {
        match self.next_byte() {
            Some(b'"') => {}
            _ => return Err(format!("expected '\"' at byte {}", self.pos)),
        }
        let mut out = String::new();
        while let Some(b) = self.peek() {
            if b == b'"' {
                self.pos += 1;
                return Ok(out);
            }
            if b == b'\\' {
                self.pos += 1;
                let esc = self
                    .next_byte()
                    .ok_or_else(|| "unexpected EOF after backslash".to_string())?;
                match esc {
                    b'"' => out.push('"'),
                    b'\\' => out.push('\\'),
                    b'/' => out.push('/'),
                    b'b' => out.push('\u{0008}'),
                    b'f' => out.push('\u{000C}'),
                    b'n' => out.push('\n'),
                    b'r' => out.push('\r'),
                    b't' => out.push('\t'),
                    b'u' => {
                        let code = self.parse_hex4()?;
                        if (0xD800..=0xDBFF).contains(&code) {
                            let is_u = self.next_byte() == Some(b'\\')
                                && self.next_byte() == Some(b'u');
                            if !is_u {
                                return Err(format!(
                                    "missing low surrogate after 0x{:04x} at byte {}",
                                    code, self.pos
                                ));
                            }
                            let low = self.parse_hex4()?;
                            if !(0xDC00..=0xDFFF).contains(&low) {
                                return Err(format!(
                                    "invalid low surrogate 0x{:04x} at byte {}",
                                    low, self.pos
                                ));
                            }
                            let combined = 0x10000u32
                                + ((((code as u32) - 0xD800) << 10) | ((low as u32) - 0xDC00));
                            let ch = char::from_u32(combined).ok_or_else(|| {
                                format!("invalid unicode scalar 0x{:x}", combined)
                            })?;
                            out.push(ch);
                        } else if (0xDC00..=0xDFFF).contains(&code) {
                            return Err(format!(
                                "unpaired low surrogate 0x{:04x} at byte {}",
                                code, self.pos
                            ));
                        } else {
                            let ch = char::from_u32(code as u32).ok_or_else(|| {
                                format!("invalid unicode scalar 0x{:04x}", code)
                            })?;
                            out.push(ch);
                        }
                    }
                    other => {
                        return Err(format!(
                            "invalid escape sequence '\\{}' at byte {}",
                            other as char, self.pos
                        ))
                    }
                }
            } else if b < 0x20 {
                return Err(format!(
                    "unescaped control character 0x{:02x} at byte {}",
                    b, self.pos
                ));
            } else {
                let rest = std::str::from_utf8(&self.bytes[self.pos..])
                    .map_err(|e| format!("invalid UTF-8 at byte {}: {}", self.pos, e))?;
                let ch = rest
                    .chars()
                    .next()
                    .ok_or_else(|| "unexpected EOF in string".to_string())?;
                out.push(ch);
                self.pos += ch.len_utf8();
            }
        }
        Err("unterminated JSON string".to_string())
    }

    fn parse_number(&mut self) -> Result<JsonValue, String> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos += 1;
        }
        match self.peek() {
            Some(b'0') => {
                self.pos += 1;
            }
            Some(b'1'..=b'9') => {
                self.pos += 1;
                while matches!(self.peek(), Some(b'0'..=b'9')) {
                    self.pos += 1;
                }
            }
            _ => return Err(format!("invalid number at byte {}", self.pos)),
        }
        if self.peek() == Some(b'.') {
            self.pos += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(format!("invalid fraction in number at byte {}", self.pos));
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        if matches!(self.peek(), Some(b'e') | Some(b'E')) {
            self.pos += 1;
            if matches!(self.peek(), Some(b'+') | Some(b'-')) {
                self.pos += 1;
            }
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(format!("invalid exponent in number at byte {}", self.pos));
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        let s = std::str::from_utf8(&self.bytes[start..self.pos])
            .map_err(|e| format!("invalid UTF-8 in number: {}", e))?;
        Ok(JsonValue::Number(s.to_string()))
    }

    fn parse_array(&mut self) -> Result<JsonValue, String> {
        self.pos += 1; // consume '['
        let mut items = Vec::new();
        self.skip_ws();
        if self.peek() == Some(b']') {
            self.pos += 1;
            return Ok(JsonValue::Array(items));
        }
        loop {
            items.push(self.parse_value()?);
            self.skip_ws();
            match self.peek() {
                Some(b',') => {
                    self.pos += 1;
                }
                Some(b']') => {
                    self.pos += 1;
                    return Ok(JsonValue::Array(items));
                }
                _ => {
                    return Err(format!(
                        "expected ',' or ']' in array at byte {}",
                        self.pos
                    ))
                }
            }
        }
    }

    fn parse_object(&mut self) -> Result<JsonValue, String> {
        self.pos += 1; // consume '{'
        let mut map = BTreeMap::new();
        self.skip_ws();
        if self.peek() == Some(b'}') {
            self.pos += 1;
            return Ok(JsonValue::Object(map));
        }
        loop {
            self.skip_ws();
            let key = self.parse_string()?;
            self.skip_ws();
            if self.next_byte() != Some(b':') {
                return Err(format!("expected ':' after key '{}' at byte {}", key, self.pos));
            }
            let val = self.parse_value()?;
            map.insert(key, val);
            self.skip_ws();
            match self.peek() {
                Some(b',') => {
                    self.pos += 1;
                }
                Some(b'}') => {
                    self.pos += 1;
                    return Ok(JsonValue::Object(map));
                }
                _ => {
                    return Err(format!(
                        "expected ',' or '}}' in object at byte {}",
                        self.pos
                    ))
                }
            }
        }
    }
}

// ============================================================================
// JSON Field Extraction Helpers
// ============================================================================

fn as_object(val: &JsonValue) -> Result<&BTreeMap<String, JsonValue>, String> {
    match val {
        JsonValue::Object(map) => Ok(map),
        _ => Err("expected JSON object".to_string()),
    }
}

fn get_string(map: &BTreeMap<String, JsonValue>, key: &str) -> String {
    match map.get(key) {
        Some(JsonValue::String(s)) => s.clone(),
        _ => String::new(),
    }
}

fn get_bool(map: &BTreeMap<String, JsonValue>, key: &str, default: bool) -> bool {
    match map.get(key) {
        Some(JsonValue::Bool(b)) => *b,
        _ => default,
    }
}

fn get_bool_any(map: &BTreeMap<String, JsonValue>, keys: &[&str], default: bool) -> bool {
    for key in keys {
        if let Some(JsonValue::Bool(b)) = map.get(*key) {
            return *b;
        }
    }
    default
}

fn get_i32(map: &BTreeMap<String, JsonValue>, key: &str, default: i32) -> i32 {
    match map.get(key) {
        Some(JsonValue::Number(s)) => s
            .parse::<i32>()
            .or_else(|_| s.parse::<f64>().map(|f| f as i32))
            .unwrap_or(default),
        _ => default,
    }
}

fn get_opt_i64(map: &BTreeMap<String, JsonValue>, key: &str) -> Option<i64> {
    match map.get(key) {
        Some(JsonValue::Number(s)) => s
            .parse::<i64>()
            .ok()
            .or_else(|| s.parse::<f64>().ok().map(|f| f as i64)),
        _ => None,
    }
}

fn get_opt_usize(map: &BTreeMap<String, JsonValue>, key: &str) -> Option<usize> {
    match map.get(key) {
        Some(JsonValue::Number(s)) => s.parse::<usize>().ok(),
        _ => None,
    }
}

fn get_string_vec(map: &BTreeMap<String, JsonValue>, keys: &[&str]) -> Vec<String> {
    for key in keys {
        if let Some(JsonValue::Array(items)) = map.get(*key) {
            return items
                .iter()
                .filter_map(|v| match v {
                    JsonValue::String(s) => Some(s.clone()),
                    _ => None,
                })
                .collect();
        }
    }
    Vec::new()
}

// ============================================================================
// JSON Output Serialization Helpers
// ============================================================================

fn escape_json_string(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{0008}' => out.push_str("\\b"),
            '\u{000C}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                let code = c as u32;
                let hex = b"0123456789abcdef";
                out.push_str("\\u00");
                out.push(hex[((code >> 4) & 0xF) as usize] as char);
                out.push(hex[(code & 0xF) as usize] as char);
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn push_kv_str(out: &mut String, key: &str, val: &str, comma: bool) {
    if comma {
        out.push(',');
    }
    escape_json_string(key, out);
    out.push(':');
    escape_json_string(val, out);
}

fn push_kv_opt_str(out: &mut String, key: &str, val: Option<&str>, comma: bool) {
    if comma {
        out.push(',');
    }
    escape_json_string(key, out);
    out.push(':');
    match val {
        Some(s) => escape_json_string(s, out),
        None => out.push_str("null"),
    }
}

fn push_kv_bool(out: &mut String, key: &str, val: bool, comma: bool) {
    if comma {
        out.push(',');
    }
    escape_json_string(key, out);
    out.push(':');
    out.push_str(if val { "true" } else { "false" });
}

fn push_kv_usize(out: &mut String, key: &str, val: usize, comma: bool) {
    if comma {
        out.push(',');
    }
    escape_json_string(key, out);
    out.push(':');
    out.push_str(&val.to_string());
}

fn push_kv_opt_i64(out: &mut String, key: &str, val: Option<i64>, comma: bool) {
    if comma {
        out.push(',');
    }
    escape_json_string(key, out);
    out.push(':');
    match val {
        Some(n) => out.push_str(&n.to_string()),
        None => out.push_str("null"),
    }
}

fn push_kv_str_vec(out: &mut String, key: &str, vals: &[String], comma: bool) {
    if comma {
        out.push(',');
    }
    escape_json_string(key, out);
    out.push_str(":[");
    for (i, item) in vals.iter().enumerate() {
        if i > 0 {
            out.push(',');
        }
        escape_json_string(item, out);
    }
    out.push(']');
}

fn category_name(cat: &mail_triage::BroadCategory) -> &'static str {
    match cat {
        mail_triage::BroadCategory::SpamFolder => "SpamFolder",
        mail_triage::BroadCategory::FinanceImportant => "FinanceImportant",
        mail_triage::BroadCategory::SocialDm => "SocialDm",
        mail_triage::BroadCategory::SocialDigest => "SocialDigest",
        mail_triage::BroadCategory::HrApplicantReply => "HrApplicantReply",
        mail_triage::BroadCategory::HrMatchingDigest => "HrMatchingDigest",
        mail_triage::BroadCategory::BookingOrder => "BookingOrder",
        mail_triage::BroadCategory::FinanceRelatedNotice => "FinanceRelatedNotice",
        mail_triage::BroadCategory::SystemDevNotice => "SystemDevNotice",
        mail_triage::BroadCategory::PromoNewsletter => "PromoNewsletter",
        mail_triage::BroadCategory::ContentNewsletter => "ContentNewsletter",
        mail_triage::BroadCategory::HumanConversation => "HumanConversation",
        mail_triage::BroadCategory::Other => "Other",
    }
}

fn verdict_kind_name(kind: &core_verdict::VerdictKind) -> &'static str {
    match kind {
        core_verdict::VerdictKind::Pass => "Pass",
        core_verdict::VerdictKind::Block => "Block",
        core_verdict::VerdictKind::Undecided => "Undecided",
    }
}

fn channel_kind_name(ch: &core_verdict::ChannelKind) -> &'static str {
    match ch {
        core_verdict::ChannelKind::PromoMarketing => "PromoMarketing",
        core_verdict::ChannelKind::ExpiredOtp => "ExpiredOtp",
        core_verdict::ChannelKind::SpamConfirmTrash => "SpamConfirmTrash",
        core_verdict::ChannelKind::None => "None",
    }
}

fn stage_kind_name(stage: &core_verdict::StageKind) -> &'static str {
    match stage {
        core_verdict::StageKind::Finalized => "Finalized",
        core_verdict::StageKind::Staged => "Staged",
    }
}

fn format_core_error(err: &core_verdict::CoreError) -> String {
    match err {
        core_verdict::CoreError::EmptyRuleProvenance => "EmptyRuleProvenance".to_string(),
        core_verdict::CoreError::CoverageMismatch => "CoverageMismatch".to_string(),
        core_verdict::CoreError::DuplicateMessageId(ids) => {
            format!("DuplicateMessageId: {}", ids.join(", "))
        }
    }
}

fn write_error_json(msg: &str) {
    let mut out = String::new();
    out.push('{');
    push_kv_bool(&mut out, "ok", false, false);
    push_kv_str(&mut out, "error", msg, true);
    out.push_str("}\n");
    let _ = io::stdout().write_all(out.as_bytes());
    let _ = io::stdout().flush();
}

// ============================================================================
// Bridge Execution Pipeline
// ============================================================================

struct EmailMeta {
    year: Option<i64>,
    unsubscribe_url: String,
    subject: String,
    in_spam: bool,
    has_list_unsubscribe: bool,
    auth_status: String,
    attachment_exts: Vec<String>,
}

fn run() -> Result<String, String> {
    let mut input = String::new();
    io::stdin()
        .read_to_string(&mut input)
        .map_err(|e| format!("failed to read stdin: {}", e))?;

    let root_val = JsonParser::new(&input).parse()?;
    let root = as_object(&root_val)?;

    let rule_provenance = get_string(root, "rule_provenance");
    let min_age_days = get_i32(root, "min_age_days", 30);
    let scan_complete = get_bool(root, "scan_complete", true);
    let unreadable_count = get_opt_usize(root, "unreadable_count").unwrap_or(0);

    let raw_email_vals = match root.get("emails") {
        Some(JsonValue::Array(arr)) => arr.as_slice(),
        None => &[],
        Some(_) => return Err("'emails' must be a JSON array".to_string()),
    };

    let mut triage_records = Vec::with_capacity(raw_email_vals.len());
    let mut email_inputs = Vec::with_capacity(raw_email_vals.len());
    let mut metas = Vec::with_capacity(raw_email_vals.len());

    for (idx, val) in raw_email_vals.iter().enumerate() {
        let obj = as_object(val)
            .map_err(|_| format!("emails[{}] must be a JSON object", idx))?;

        let raw = mail_triage::RawEmail {
            message_id: get_string(obj, "message_id"),
            thread_id: get_string(obj, "thread_id"),
            from_raw: get_string(obj, "from_raw"),
            age_days: get_i32(obj, "age_days", 0),
            labels: get_string_vec(obj, &["labels"]),
            in_spam: get_bool(obj, "in_spam", false),
            auth_status: get_string(obj, "auth_status"),
            is_starred: get_bool(obj, "is_starred", false),
            user_replied: get_bool(obj, "user_replied", false),
            attachment_exts: get_string_vec(obj, &["attachment_exts", "attachments"]),
            has_list_unsubscribe: get_bool(obj, "has_list_unsubscribe", false),
            is_bulk_auto: get_bool(obj, "is_bulk_auto", false),
            subject: get_string(obj, "subject"),
            body_raw: get_string(obj, "body_raw"),
            body_extraction_failed: get_bool(obj, "body_extraction_failed", false),
            parse_error: get_bool(obj, "parse_error", false),
        };

        let tri = mail_triage::triage_email(&raw);

        let email_input = core_verdict::EmailInput {
            message_id: raw.message_id.clone(),
            thread_id: raw.thread_id.clone(),
            from_addr: tri.from_addr.clone(),
            from_domain: tri.from_domain.clone(),
            age_days: raw.age_days,
            labels: raw.labels.clone(),
            in_spam: raw.in_spam,
            auth_status: raw.auth_status.clone(),
            is_starred: raw.is_starred,
            user_replied: raw.user_replied,
            attachment_exts: raw.attachment_exts.clone(),
            has_list_unsubscribe: raw.has_list_unsubscribe,
            is_bulk_auto: raw.is_bulk_auto,
            subject: raw.subject.clone(),
            body_clean: tri.body_clean.clone(),
            disclaimer_stripped: tri.disclaimer_stripped,
            body_truncated: tri.body_truncated,
            body_extraction_failed: raw.body_extraction_failed,
            parse_error: raw.parse_error,
        };

        let meta = EmailMeta {
            year: get_opt_i64(obj, "year"),
            unsubscribe_url: get_string(obj, "unsubscribe_url"),
            subject: raw.subject,
            in_spam: raw.in_spam,
            has_list_unsubscribe: raw.has_list_unsubscribe,
            auth_status: raw.auth_status,
            attachment_exts: raw.attachment_exts,
        };

        triage_records.push(tri);
        email_inputs.push(email_input);
        metas.push(meta);
    }

    let delta_vals = match root.get("live_deltas") {
        Some(JsonValue::Array(arr)) => arr.as_slice(),
        None => &[],
        Some(_) => return Err("'live_deltas' must be a JSON array".to_string()),
    };

    let mut live_deltas = Vec::with_capacity(delta_vals.len());
    for (idx, val) in delta_vals.iter().enumerate() {
        let obj = as_object(val)
            .map_err(|_| format!("live_deltas[{}] must be a JSON object", idx))?;
        live_deltas.push(core_verdict::LiveDelta {
            message_id: get_string(obj, "message_id"),
            thread_id: get_string(obj, "thread_id"),
            added_starred: get_bool_any(obj, &["added_starred", "added_star"], false),
            added_replied: get_bool_any(obj, &["added_replied", "added_reply"], false),
            added_labels: get_string_vec(obj, &["added_labels"]),
        });
    }

    let category_summary = mail_triage::summarize_categories(&triage_records);

    let total_input =
        get_opt_usize(root, "total_input").unwrap_or(email_inputs.len() + unreadable_count);

    let batch = core_verdict::BatchInput {
        rule_provenance,
        total_input,
        unreadable_count,
        scan_complete,
        emails: email_inputs,
        live_deltas,
    };

    core_verdict::check_pre_gates(&batch).map_err(|e| format_core_error(&e))?;
    let batch_output = core_verdict::reconcile_and_finalize(batch, min_age_days)
        .map_err(|e| format_core_error(&e))?;

    let mut out = String::new();
    out.push('{');
    push_kv_bool(&mut out, "ok", true, false);
    push_kv_str(&mut out, "stage", stage_kind_name(&batch_output.stage), true);
    push_kv_bool(&mut out, "scan_complete", scan_complete, true);
    push_kv_usize(&mut out, "evaluated", batch_output.evaluated, true);
    push_kv_usize(&mut out, "pass_count", batch_output.pass_count, true);
    push_kv_usize(&mut out, "block_count", batch_output.block_count, true);
    push_kv_usize(&mut out, "undecided_count", batch_output.undecided_count, true);

    out.push_str(",\"category_summary\":{");
    push_kv_usize(&mut out, "total", category_summary.total, false);
    push_kv_usize(&mut out, "spam_folder", category_summary.spam_folder, true);
    push_kv_usize(&mut out, "finance_important", category_summary.finance_important, true);
    push_kv_usize(&mut out, "social_dm", category_summary.social_dm, true);
    push_kv_usize(&mut out, "social_digest", category_summary.social_digest, true);
    push_kv_usize(&mut out, "hr_applicant_reply", category_summary.hr_applicant_reply, true);
    push_kv_usize(&mut out, "hr_matching_digest", category_summary.hr_matching_digest, true);
    push_kv_usize(&mut out, "booking_order", category_summary.booking_order, true);
    push_kv_usize(&mut out, "finance_related_notice", category_summary.finance_related_notice, true);
    push_kv_usize(&mut out, "system_dev_notice", category_summary.system_dev_notice, true);
    push_kv_usize(&mut out, "promo_newsletter", category_summary.promo_newsletter, true);
    push_kv_usize(&mut out, "content_newsletter", category_summary.content_newsletter, true);
    push_kv_usize(&mut out, "human_conversation", category_summary.human_conversation, true);
    push_kv_usize(&mut out, "other", category_summary.other, true);
    out.push('}');

    out.push_str(",\"domain_stats\":[");
    for (i, ds) in batch_output.domain_stats.iter().enumerate() {
        if i > 0 {
            out.push(',');
        }
        out.push('{');
        push_kv_str(&mut out, "from_domain", &ds.domain, false);
        push_kv_usize(&mut out, "total", ds.total, true);
        push_kv_usize(&mut out, "pass_count", ds.pass_promo, true);
        push_kv_usize(&mut out, "block_count", ds.block, true);
        push_kv_usize(&mut out, "undecided_count", ds.undecided, true);
        push_kv_usize(&mut out, "in_spam", ds.in_spam, true);
        push_kv_bool(&mut out, "auth_all_pass", ds.auth_all_pass, true);
        out.push('}');
    }
    out.push(']');

    out.push_str(",\"records\":[");
    for (i, ((tri, meta), v)) in triage_records
        .iter()
        .zip(metas.iter())
        .zip(batch_output.verdicts.iter())
        .enumerate()
    {
        if i > 0 {
            out.push(',');
        }
        out.push('{');
        push_kv_str(&mut out, "message_id", &v.message_id, false);
        push_kv_str(&mut out, "thread_id", &v.thread_id, true);
        push_kv_str(&mut out, "from_addr", &tri.from_addr, true);
        push_kv_str(&mut out, "from_domain", &v.from_domain, true);
        push_kv_str(&mut out, "category", category_name(&tri.category), true);
        push_kv_str(&mut out, "head_snippet", &tri.head_snippet, true);
        push_kv_str(&mut out, "tail_snippet", &tri.tail_snippet, true);
        push_kv_opt_i64(&mut out, "year", meta.year, true);
        push_kv_str(&mut out, "unsubscribe_url", &meta.unsubscribe_url, true);
        push_kv_str(&mut out, "subject", &meta.subject, true);
        push_kv_bool(&mut out, "in_spam", meta.in_spam, true);
        push_kv_bool(
            &mut out,
            "has_list_unsubscribe",
            meta.has_list_unsubscribe,
            true,
        );
        push_kv_str(&mut out, "auth_status", &meta.auth_status, true);
        push_kv_str(&mut out, "kind", verdict_kind_name(&v.kind), true);
        push_kv_str(&mut out, "channel", channel_kind_name(&v.channel), true);
        push_kv_bool(&mut out, "spam_rescue_review", v.spam_rescue_review, true);
        push_kv_bool(&mut out, "phishing_suspect", v.phishing_suspect, true);
        push_kv_str(&mut out, "gate_id", &v.gate_id, true);
        push_kv_str(&mut out, "rule_id", &v.rule_id, true);
        push_kv_str(&mut out, "matched_field", &v.matched_field, true);
        push_kv_str(&mut out, "matched_context", &v.matched_context, true);
        push_kv_bool(&mut out, "disclaimer_stripped", v.disclaimer_stripped, true);
        push_kv_bool(&mut out, "body_truncated", v.body_truncated, true);
        push_kv_opt_str(
            &mut out,
            "reconciled_from",
            v.reconciled_from.as_deref(),
            true,
        );
        push_kv_str_vec(&mut out, "attachment_exts", &meta.attachment_exts, true);
        push_kv_str_vec(&mut out, "gates_passed", &v.gates_passed, true);
        out.push('}');
    }
    out.push_str("]}\n");

    Ok(out)
}

fn main() {
    match run() {
        Ok(json_out) => {
            if let Err(e) = io::stdout().write_all(json_out.as_bytes()) {
                let _ = writeln!(io::stderr(), "write error: {}", e);
                process::exit(1);
            }
            let _ = io::stdout().flush();
        }
        Err(err_msg) => {
            write_error_json(&err_msg);
            process::exit(1);
        }
    }
}
