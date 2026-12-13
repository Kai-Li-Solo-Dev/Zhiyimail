use std::default::Default;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum VerdictKind {
    Pass,
    Block,
    Undecided,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ChannelKind {
    PromoMarketing,
    ExpiredOtp,
    SpamConfirmTrash,
    None,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum StageKind {
    Staged,
    Finalized,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CoreError {
    EmptyRuleProvenance,
    CoverageMismatch,
    DuplicateMessageId(Vec<String>),
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct EmailInput {
    pub message_id: String,
    pub thread_id: String,
    pub from_addr: String,
    pub from_domain: String,
    pub age_days: i32,
    pub labels: Vec<String>,
    pub in_spam: bool,
    pub auth_status: String,
    pub is_starred: bool,
    pub user_replied: bool,
    pub attachment_exts: Vec<String>,
    pub has_list_unsubscribe: bool,
    pub is_bulk_auto: bool,
    pub subject: String,
    pub body_clean: String,
    pub disclaimer_stripped: bool,
    pub body_truncated: bool,
    pub body_extraction_failed: bool,
    pub parse_error: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct LiveDelta {
    pub message_id: String,
    pub thread_id: String,
    pub added_starred: bool,
    pub added_replied: bool,
    pub added_labels: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EmailVerdict {
    pub message_id: String,
    pub thread_id: String,
    pub from_domain: String,
    pub kind: VerdictKind,
    pub channel: ChannelKind,
    pub spam_rescue_review: bool,
    pub phishing_suspect: bool,
    pub gate_id: String,
    pub rule_id: String,
    pub matched_field: String,
    pub matched_context: String,
    pub disclaimer_stripped: bool,
    pub body_truncated: bool,
    pub reconciled_from: Option<String>,
    pub gates_passed: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct BatchInput {
    pub rule_provenance: String,
    pub total_input: usize,
    pub unreadable_count: usize,
    pub scan_complete: bool,
    pub emails: Vec<EmailInput>,
    pub live_deltas: Vec<LiveDelta>,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct DomainStats {
    pub domain: String,
    pub total: usize,
    pub pass_promo: usize,
    pub block: usize,
    pub undecided: usize,
    pub in_spam: usize,
    pub auth_all_pass: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BatchOutput {
    pub stage: StageKind,
    pub evaluated: usize,
    pub pass_count: usize,
    pub block_count: usize,
    pub undecided_count: usize,
    pub verdicts: Vec<EmailVerdict>,
    pub domain_stats: Vec<DomainStats>,
}

pub fn has_ascii_word(haystack: &str, word: &str) -> bool {
    let h = haystack.to_ascii_lowercase();
    let w = word.to_ascii_lowercase();
    let (hb, wb) = (h.as_bytes(), w.as_bytes());
    if wb.is_empty() || wb.len() > hb.len() {
        return false;
    }
    let is_boundary = |idx: usize| {
        hb.get(idx)
            .map_or(true, |b| !b.is_ascii_alphanumeric() && *b != b'_')
    };
    (0..=hb.len() - wb.len()).any(|i| {
        &hb[i..i + wb.len()] == wb && (i == 0 || is_boundary(i - 1)) && is_boundary(i + wb.len())
    })
}

pub fn extract_context(text: &str, needle: &str) -> String {
    if text.is_empty() || needle.is_empty() {
        return String::new();
    }
    let lower_text = text.to_ascii_lowercase();
    let lower_needle = needle.to_ascii_lowercase();
    let pos = match lower_text.find(&lower_needle) {
        Some(p) => p,
        None => return String::new(),
    };
    let end = pos + lower_needle.len();
    let before: String = text[..pos]
        .chars()
        .rev()
        .take(16)
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
        .collect();
    let matched = &text[pos..end];
    let after: String = text[end..].chars().take(16).collect();
    format!("{}{}{}", before, matched, after).trim().to_string()
}

pub fn is_gov_domain(domain: &str) -> bool {
    let lower = domain.trim().to_ascii_lowercase();
    lower.ends_with(".gov") || lower.ends_with(".gov.tw") || lower.contains(".gov.")
}

pub fn is_finance_domain(domain: &str) -> bool {
    let lower = domain.trim().to_ascii_lowercase();
    let patterns = [
        "bank",
        "cathaybk",
        "cathaysec",
        "bok.com.tw",
        "esunbank",
        "ctbcbank",
        "fubon",
        "taishinbank",
        "sinopac",
        "yuanta",
    ];
    patterns.iter().any(|p| lower.contains(p))
}

pub fn has_charge_with_amount(subject: &str, body: &str) -> Option<String> {
    let combined = format!("{} {}", subject, body);
    let lower = combined.to_ascii_lowercase();
    let prefixes = ["nt$", "usd", "twd", "eur", "$", "£", "¥"];
    let has_pre = prefixes.iter().any(|sym| {
        lower.match_indices(sym).any(|(pos, _)| {
            lower[pos + sym.len()..]
                .trim_start()
                .as_bytes()
                .first()
                .map_or(false, u8::is_ascii_digit)
        })
    });
    let has_post = lower.match_indices('元').any(|(pos, _)| {
        lower[..pos]
            .trim_end()
            .as_bytes()
            .last()
            .map_or(false, u8::is_ascii_digit)
    });
    if !has_pre && !has_post {
        return None;
    }
    let ascii_verbs = ["charged", "paid", "billed", "renewed", "debited"];
    let cjk_verbs = ["扣款", "刷卡消費", "刷卡成功", "付款成功", "入帳", "匯款"];
    ascii_verbs
        .iter()
        .find(|v| has_ascii_word(&combined, v))
        .or_else(|| cjk_verbs.iter().find(|v| combined.contains(**v)))
        .map(|v| (*v).to_string())
}

pub fn match_keyword_list(
    text: &str,
    ascii_words: &[&str],
    cjk_terms: &[&str],
) -> Option<String> {
    cjk_terms
        .iter()
        .find(|term| text.contains(**term))
        .or_else(|| ascii_words.iter().find(|word| has_ascii_word(text, word)))
        .map(|s| (*s).to_string())
}

pub fn find_digit_code_otp(text: &str) -> Option<String> {
    let lower = text.to_ascii_lowercase();
    let bytes = lower.as_bytes();
    let is_word = |b: u8| b.is_ascii_alphanumeric() || b == b'_';
    for (pos, _) in lower.match_indices("digit code") {
        if pos < 2 || ![b' ', b'-'].contains(&bytes[pos - 1]) {
            continue;
        }
        let end = pos + 10 + usize::from(bytes.get(pos + 10) == Some(&b's'));
        if bytes.get(end).copied().map_or(false, is_word) {
            continue;
        }
        let start = bytes[..pos - 1]
            .iter()
            .rposition(|b| !b.is_ascii_digit())
            .map_or(0, |i| i + 1);
        if start < pos - 1 && (start == 0 || !is_word(bytes[start - 1])) {
            return Some(lower[start..end].to_string());
        }
    }
    None
}

pub fn find_otp_keyword(subject: &str, body: &str) -> Option<(String, String)> {
    let cjk = ["驗證碼", "動態密碼"];
    let ascii = [
        "verification code",
        "verification codes",
        "one-time code",
        "otp",
    ];
    let find_in = |text: &str| {
        match_keyword_list(text, &ascii, &cjk).or_else(|| find_digit_code_otp(text))
    };
    find_in(subject)
        .map(|kw| ("subject".to_string(), kw))
        .or_else(|| find_in(body).map(|kw| ("body_clean".to_string(), kw)))
}

pub fn find_hard_protect_keyword(subject: &str, body: &str) -> Option<(String, String, String)> {
    let rules: [(&str, &[&str], &[&str]); 3] = [
        (
            "hard.finance",
            &["invoice", "invoices", "receipt", "receipts", "billing", "statement", "statements", "tax"],
            &["發票", "收據", "對帳單", "帳單", "報稅", "所得稅", "保單", "收款確認", "實際支付", "消費授權", "消費彙整", "刷卡消費"],
        ),
        (
            "hard.legal",
            &["contract", "contracts", "agreement", "agreements"],
            &["合約", "契約", "訴訟", "律師"],
        ),
        (
            "hard.security",
            &["recovery code", "recovery codes", "backup code", "backup codes", "password changed"],
            &["恢復碼", "備用碼", "密碼已變更", "異地登入", "登入成功通知"],
        ),
    ];
    for (rule_id, ascii, cjk) in rules {
        if let Some(kw) = match_keyword_list(subject, ascii, cjk) {
            return Some((rule_id.to_string(), "subject".to_string(), kw));
        }
        if let Some(kw) = match_keyword_list(body, ascii, cjk) {
            return Some((rule_id.to_string(), "body_clean".to_string(), kw));
        }
    }
    has_charge_with_amount(subject, body).map(|kw| {
        let field = if subject.to_ascii_lowercase().contains(&kw.to_ascii_lowercase()) {
            "subject"
        } else {
            "body_clean"
        };
        ("hard.charge_amount".to_string(), field.to_string(), kw)
    })
}

pub fn check_pre_gates(batch: &BatchInput) -> Result<(), CoreError> {
    if batch.rule_provenance.trim().is_empty() {
        return Err(CoreError::EmptyRuleProvenance);
    }
    if batch.emails.len() + batch.unreadable_count != batch.total_input {
        return Err(CoreError::CoverageMismatch);
    }
    let mut seen = std::collections::HashSet::new();
    let mut dups = std::collections::BTreeSet::new();
    for e in &batch.emails {
        if !seen.insert(&e.message_id) {
            dups.insert(e.message_id.clone());
        }
    }
    if !dups.is_empty() {
        return Err(CoreError::DuplicateMessageId(dups.into_iter().collect()));
    }
    Ok(())
}

pub fn make_verdict(
    email: &EmailInput,
    kind: VerdictKind,
    channel: ChannelKind,
    gate_id: &str,
    rule_id: &str,
    matched_field: &str,
    matched_context: String,
    gates_passed: Vec<String>,
) -> EmailVerdict {
    EmailVerdict {
        message_id: email.message_id.clone(),
        thread_id: email.thread_id.clone(),
        from_domain: email.from_domain.clone(),
        kind,
        channel,
        spam_rescue_review: false,
        phishing_suspect: false,
        gate_id: gate_id.to_string(),
        rule_id: rule_id.to_string(),
        matched_field: matched_field.to_string(),
        matched_context,
        disclaimer_stripped: email.disclaimer_stripped,
        body_truncated: email.body_truncated,
        reconciled_from: None,
        gates_passed,
    }
}

pub fn check_integrity(email: &EmailInput) -> Option<EmailVerdict> {
    let checks = [
        (email.parse_error, "integrity.parse_error", "parse_error"),
        (email.body_extraction_failed, "integrity.body_extraction_failed", "body_extraction_failed"),
        (email.body_truncated, "integrity.body_truncated", "body_truncated"),
        (email.message_id.trim().is_empty(), "integrity.empty_message_id", "message_id"),
        (email.from_addr.trim().is_empty(), "integrity.empty_from_addr", "from_addr"),
        (email.subject.trim().is_empty(), "integrity.empty_subject", "subject"),
        (email.age_days < 0, "integrity.negative_age", "age_days"),
    ];
    let (_, rule, field) = checks.iter().find(|(hit, _, _)| *hit)?;
    let ctx = if *field == "age_days" {
        email.age_days.to_string()
    } else {
        String::new()
    };
    Some(make_verdict(
        email,
        VerdictKind::Undecided,
        ChannelKind::None,
        "gate.v1.integrity",
        rule,
        field,
        ctx,
        vec![],
    ))
}

pub fn apply_spam_protection(
    email: &EmailInput,
    rule_id: &str,
    field: &str,
    ctx: String,
    is_permanent_flag: bool,
) -> EmailVerdict {
    let passed = vec!["gate.v1.integrity".to_string()];
    if !is_permanent_flag && email.in_spam && email.auth_status == "fail" {
        let mut v = make_verdict(
            email, VerdictKind::Undecided, ChannelKind::None,
            "gate.v1.hard_protect", rule_id, field, ctx, passed,
        );
        v.phishing_suspect = true;
        return v;
    }
    let mut v = make_verdict(
        email, VerdictKind::Block, ChannelKind::None,
        "gate.v1.hard_protect", rule_id, field, ctx, passed,
    );
    v.spam_rescue_review = email.in_spam && email.auth_status != "fail";
    v
}

pub fn check_hard_protect(email: &EmailInput, min_age_days: i32) -> Option<EmailVerdict> {
    let sent_draft = email.labels.iter().find(|l| *l == "SENT" || *l == "DRAFT");
    let perm = [
        (email.is_starred, "hard.starred", "is_starred", "true"),
        (email.user_replied, "hard.user_replied", "user_replied", "true"),
        (sent_draft.is_some(), "hard.sent_or_draft", "labels", sent_draft.map_or("", |s| s.as_str())),
    ];
    if let Some((_, rule, field, ctx)) = perm.iter().find(|(hit, _, _, _)| *hit) {
        return Some(apply_spam_protection(email, rule, field, (*ctx).to_string(), true));
    }
    if is_gov_domain(&email.from_domain) {
        return Some(apply_spam_protection(
            email, "hard.gov_domain", "from_domain", email.from_domain.clone(), false,
        ));
    }
    let otp_hit = (email.age_days <= min_age_days)
        .then(|| find_otp_keyword(&email.subject, &email.body_clean).map(|(f, kw)| ("hard.recent_otp".to_string(), f, kw)))
        .flatten();
    let text_hit = otp_hit.or_else(|| find_hard_protect_keyword(&email.subject, &email.body_clean));
    if let Some((rule, field, kw)) = text_hit {
        let src = if field == "subject" { &email.subject } else { &email.body_clean };
        return Some(apply_spam_protection(email, &rule, &field, extract_context(src, &kw), false));
    }
    email.in_spam.then_some(make_verdict(
        email, VerdictKind::Pass, ChannelKind::SpamConfirmTrash,
        "gate.v1.spam_channel", "spam.confirm_trash", "in_spam",
        "true".to_string(), vec!["gate.v1.integrity".to_string()],
    ))
}

pub fn check_conflict(email: &EmailInput, min_age_days: i32) -> Option<EmailVerdict> {
    let passed = vec!["gate.v1.integrity".to_string(), "gate.v1.hard_protect".to_string()];
    let doc_exts = [
        ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".7z", ".rar", ".csv", ".ics", ".pem", ".key",
    ];
    if let Some(ext) = email
        .attachment_exts
        .iter()
        .find(|e| doc_exts.contains(&e.to_ascii_lowercase().as_str()))
    {
        return Some(make_verdict(
            email, VerdictKind::Undecided, ChannelKind::None,
            "gate.v1.conflict", "conflict.doc_attachment", "attachment_exts", ext.clone(), passed,
        ));
    }
    if email.auth_status == "fail" {
        let mut v = make_verdict(
            email, VerdictKind::Undecided, ChannelKind::None,
            "gate.v1.conflict", "conflict.inbox_auth_fail", "auth_status", "fail".to_string(), passed,
        );
        v.phishing_suspect = true;
        return Some(v);
    }
    (email.age_days < min_age_days).then(|| {
        make_verdict(
            email, VerdictKind::Undecided, ChannelKind::None,
            "gate.v1.conflict", "conflict.too_recent", "age_days", email.age_days.to_string(), passed,
        )
    })
}

pub fn check_clear_pass(email: &EmailInput, min_age_days: i32) -> EmailVerdict {
    let passed = vec!["gate.v1.integrity".to_string(), "gate.v1.hard_protect".to_string(), "gate.v1.conflict".to_string()];
    let undecided = |g: &str, r: &str, f: &str, c: String, p: Vec<String>| {
        make_verdict(email, VerdictKind::Undecided, ChannelKind::None, g, r, f, c, p)
    };
    if email.auth_status != "pass" {
        return undecided("gate.v1.default_undecided", "default.undecided", "", String::new(), passed);
    }
    let otp_ok = [email.age_days > min_age_days, email.is_bulk_auto].iter().all(|x| *x);
    if otp_ok {
        if let Some((field, kw)) = find_otp_keyword(&email.subject, &email.body_clean) {
            let src = if field == "subject" { &email.subject } else { &email.body_clean };
            return make_verdict(email, VerdictKind::Pass, ChannelKind::ExpiredOtp, "gate.v1.clear_pass", "pass.expired_otp", &field, extract_context(src, &kw), passed);
        }
    }
    let bulk_ok = [email.has_list_unsubscribe, email.is_bulk_auto].iter().any(|x| *x);
    if !bulk_ok {
        return undecided("gate.v1.default_undecided", "default.undecided", "", String::new(), passed);
    }
    let promo_cjk = ["優惠", "特惠", "特價", "折扣", "折價", "現折", "滿額", "周年慶", "週年慶", "限時", "促銷", "特賣", "免運", "早鳥", "新品上市", "領券"];
    let promo_ascii = ["sale", "discount", "promo", "promotion", "deal", "deals", "markdown", "markdowns", "coupon", "clearance"];
    let ls = email.subject.to_ascii_lowercase();
    let b = ls.as_bytes();
    let pct = ls.match_indices("% off").any(|(i, _)| b.get(i + 5).map_or(true, |c| !c.is_ascii_alphanumeric()));
    let hit = match_keyword_list(&email.subject, &promo_ascii, &promo_cjk).or(pct.then_some("% off".to_string()));
    if let Some(kw) = hit {
        if is_finance_domain(&email.from_domain) {
            return undecided("gate.v1.clear_pass", "conflict.finance_domain_promo", "from_domain", email.from_domain.clone(), passed);
        }
        return make_verdict(email, VerdictKind::Pass, ChannelKind::PromoMarketing, "gate.v1.clear_pass", "pass.bulk_promo_signal", "subject", extract_context(&email.subject, &kw), passed);
    }
    undecided("gate.v1.default_undecided", "default.undecided", "", String::new(), passed)
}

pub fn evaluate_email(email: &EmailInput, min_age_days: i32) -> EmailVerdict {
    if let Some(v) = check_integrity(email) {
        return v;
    }
    if let Some(v) = check_hard_protect(email, min_age_days) {
        return v;
    }
    if let Some(v) = check_conflict(email, min_age_days) {
        return v;
    }
    check_clear_pass(email, min_age_days)
}

pub fn collect_protected_threads(
    verdicts: &[EmailVerdict],
    live_deltas: &[LiveDelta],
) -> (Vec<String>, Vec<String>, Vec<String>) {
    let mut delta_threads = std::collections::BTreeSet::new();
    let mut delta_msgs = std::collections::BTreeSet::new();
    for d in live_deltas {
        if !(d.added_starred || d.added_replied || !d.added_labels.is_empty()) {
            continue;
        }
        if !d.thread_id.is_empty() {
            delta_threads.insert(d.thread_id.clone());
        }
        if !d.message_id.is_empty() {
            delta_msgs.insert(d.message_id.clone());
        }
    }
    let verdict_threads: std::collections::BTreeSet<String> = verdicts
        .iter()
        .filter(|v| !v.thread_id.is_empty() && v.kind != VerdictKind::Pass)
        .map(|v| v.thread_id.clone())
        .collect();
    (
        delta_threads.into_iter().collect(),
        delta_msgs.into_iter().collect(),
        verdict_threads.into_iter().collect(),
    )
}

pub fn compute_domain_stats(emails: &[EmailInput], verdicts: &[EmailVerdict]) -> Vec<DomainStats> {
    let mut map: std::collections::BTreeMap<String, DomainStats> = std::collections::BTreeMap::new();
    for (e, v) in emails.iter().zip(verdicts.iter()) {
        let domain = v.from_domain.to_ascii_lowercase();
        let entry = map.entry(domain.clone()).or_insert_with(|| DomainStats {
            domain,
            auth_all_pass: true,
            ..Default::default()
        });
        entry.total += 1;
        entry.pass_promo += usize::from(
            v.kind == VerdictKind::Pass && v.channel == ChannelKind::PromoMarketing,
        );
        entry.block += usize::from(v.kind == VerdictKind::Block);
        entry.undecided += usize::from(v.kind == VerdictKind::Undecided);
        entry.in_spam += usize::from(e.in_spam);
        entry.auth_all_pass &= e.auth_status == "pass";
    }
    map.into_iter().map(|(_, s)| s).collect()
}

pub fn reconcile_and_finalize(
    batch: BatchInput,
    min_age_days: i32,
) -> Result<BatchOutput, CoreError> {
    check_pre_gates(&batch)?;
    let mut verdicts: Vec<EmailVerdict> = batch.emails.iter().map(|e| evaluate_email(e, min_age_days)).collect();
    let (d_threads, d_msgs, v_threads) = collect_protected_threads(&verdicts, &batch.live_deltas);
    for v in verdicts.iter_mut().filter(|v| v.kind == VerdictKind::Pass) {
        let prov = v.channel != ChannelKind::SpamConfirmTrash;
        let hit_delta = d_msgs.contains(&v.message_id) || (prov && d_threads.contains(&v.thread_id));
        let hit_thread = prov && v_threads.contains(&v.thread_id);
        let rule = hit_delta
            .then_some("reconcile.live_delta_conflict")
            .or(hit_thread.then_some("reconcile.thread_protected"));
        if let Some(rule_id) = rule {
            v.kind = VerdictKind::Block;
            v.channel = ChannelKind::None;
            v.gate_id = "gate.v1.reconcile".to_string();
            v.rule_id = rule_id.to_string();
            v.reconciled_from = Some("Pass".to_string());
        }
    }
    let pass_count = verdicts.iter().filter(|v| v.kind == VerdictKind::Pass).count();
    let block_count = verdicts.iter().filter(|v| v.kind == VerdictKind::Block).count();
    let undecided_count = verdicts.len() - pass_count - block_count;
    let (stage, domain_stats) = if batch.scan_complete {
        (StageKind::Finalized, compute_domain_stats(&batch.emails, &verdicts))
    } else {
        (StageKind::Staged, Vec::new())
    };
    Ok(BatchOutput { stage, evaluated: verdicts.len(), pass_count, block_count, undecided_count, verdicts, domain_stats })
}
