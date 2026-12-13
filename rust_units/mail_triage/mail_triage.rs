use std::default::Default;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum BroadCategory {
    SpamFolder,
    FinanceImportant,
    SocialDm,
    SocialDigest,
    HrApplicantReply,
    HrMatchingDigest,
    BookingOrder,
    FinanceRelatedNotice,
    SystemDevNotice,
    PromoNewsletter,
    ContentNewsletter,
    HumanConversation,
    Other,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct RawEmail {
    pub message_id: String,
    pub thread_id: String,
    pub from_raw: String,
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
    pub body_raw: String,
    pub body_extraction_failed: bool,
    pub parse_error: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TriageRecord {
    pub message_id: String,
    pub thread_id: String,
    pub from_addr: String,
    pub from_domain: String,
    pub body_clean: String,
    pub disclaimer_stripped: bool,
    pub body_truncated: bool,
    pub head_snippet: String,
    pub tail_snippet: String,
    pub category: BroadCategory,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct CategorySummary {
    pub total: usize,
    pub spam_folder: usize,
    pub finance_important: usize,
    pub social_dm: usize,
    pub social_digest: usize,
    pub hr_applicant_reply: usize,
    pub hr_matching_digest: usize,
    pub booking_order: usize,
    pub finance_related_notice: usize,
    pub system_dev_notice: usize,
    pub promo_newsletter: usize,
    pub content_newsletter: usize,
    pub human_conversation: usize,
    pub other: usize,
}

pub fn validate_email_candidate(raw: &str) -> Option<(String, String)> {
    let trimmed = raw.trim().to_ascii_lowercase();
    if trimmed.is_empty() || trimmed.chars().any(|c| c.is_whitespace()) {
        return None;
    }
    let mut parts = trimmed.split('@');
    let local = parts.next()?;
    let domain = parts.next()?;
    if parts.next().is_some() {
        return None;
    }
    let bad = [
        local.is_empty(),
        domain.is_empty(),
        !domain.contains('.'),
        domain.starts_with('.'),
        domain.ends_with('.'),
    ];
    if bad.iter().any(|&flag| flag) {
        return None;
    }
    let domain_owned = domain.to_string();
    Some((trimmed, domain_owned))
}

pub fn parse_from_address(from_raw: &str) -> (String, String) {
    let mut found_brackets = false;
    let mut last_valid: Option<(String, String)> = None;
    for (start, _) in from_raw.match_indices('<') {
        if let Some(rel_end) = from_raw[start + 1..].find('>') {
            found_brackets = true;
            let candidate = &from_raw[start + 1..start + 1 + rel_end];
            last_valid = validate_email_candidate(candidate).or(last_valid);
        }
    }
    if found_brackets {
        return last_valid.map_or_else(|| (String::new(), String::new()), |pair| pair);
    }
    for token in from_raw.split_whitespace() {
        let cleaned = token.trim_matches(|c: char| matches!(c, '"' | '\'' | ',' | ';'));
        if let Some(pair) = validate_email_candidate(cleaned) {
            return pair;
        }
    }
    (String::new(), String::new())
}

pub fn strip_trailing_disclaimer(body: &str) -> (String, bool) {
    const KEYWORDS: [&str; 6] = [
        "confidentiality notice",
        "privileged and confidential",
        "intended solely for the use of",
        "本郵件僅供指定收件人",
        "機密資訊",
        "請立即刪除本郵件",
    ];
    let normalized = body.replace("\r\n", "\n");
    let paras: Vec<&str> = normalized
        .split("\n\n")
        .filter(|p| !p.trim().is_empty())
        .collect();
    if paras.len() < 2 {
        return (body.to_string(), false);
    }
    if let Some(&last) = paras.last() {
        let lower_last = last.to_ascii_lowercase();
        if last.len() <= 1200 && KEYWORDS.iter().any(|k| lower_last.contains(k)) {
            let joined = paras[..paras.len() - 1].join("\n\n");
            return (joined, true);
        }
    }
    (body.to_string(), false)
}

pub fn truncate_utf8_bytes(text: &str, max_bytes: usize) -> (String, bool) {
    if text.len() <= max_bytes {
        return (text.to_string(), false);
    }
    let mut end = max_bytes;
    while end > 0 && !text.is_char_boundary(end) {
        end -= 1;
    }
    (text[..end].to_string(), true)
}

pub fn extract_head_tail_snippets(body: &str) -> (String, String) {
    let sentences: Vec<&str> = body
        .split(|c: char| matches!(c, '.' | '!' | '?' | '。' | '！' | '？' | '\n' | '\r'))
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .collect();
    let head_raw = sentences
        .iter()
        .take(2)
        .copied()
        .collect::<Vec<_>>()
        .join(" ");
    let head_snippet: String = head_raw.chars().take(300).collect();
    let tail_snippet = if sentences.len() <= 2 {
        String::new()
    } else {
        let tail_raw = sentences[sentences.len() - 2..].join(" ");
        tail_raw.chars().take(300).collect()
    };
    (head_snippet, tail_snippet)
}

pub fn has_ascii_word(haystack: &str, word: &str) -> bool {
    let h_low = haystack.to_ascii_lowercase();
    let w_low = word.to_ascii_lowercase();
    let hb = h_low.as_bytes();
    let wb = w_low.as_bytes();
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

pub fn domain_matches_any(domain: &str, targets: &[&str]) -> bool {
    let d = domain.trim().to_ascii_lowercase();
    if d.is_empty() {
        return false;
    }
    targets.iter().any(|t| {
        let target = t.trim().to_ascii_lowercase();
        let is_sub = d.len() > target.len()
            && d.ends_with(&target)
            && d.as_bytes().get(d.len() - target.len() - 1) == Some(&b'.');
        !target.is_empty() && (d == target || is_sub)
    })
}

pub fn is_finance_important(email: &RawEmail, from_domain: &str, body_clean: &str) -> bool {
    const GOV_SUFFIXES: [&str; 2] = [".gov", ".gov.tw"];
    const ZH_KWS: [&str; 13] = [
        "發票", "收據", "對帳單", "帳單", "報稅", "保單", "合約",
        "收款確認", "實際支付", "消費授權", "消費彙整", "刷卡消費", "登入成功通知",
    ];
    const EN_KWS: [&str; 14] = [
        "invoice", "invoices", "receipt", "receipts", "billing",
        "statement", "statements", "tax", "contract", "contracts",
        "recovery code", "recovery codes", "backup code", "backup codes",
    ];
    let d = from_domain.trim().to_ascii_lowercase();
    let is_sent_draft = email
        .labels
        .iter()
        .any(|l| ["SENT", "DRAFT"].iter().any(|t| l.eq_ignore_ascii_case(t)));
    let is_gov = GOV_SUFFIXES.iter().any(|s| d.ends_with(s)) || d.contains(".gov.");
    let texts = [email.subject.as_str(), body_clean];
    let has_zh = ZH_KWS.iter().any(|k| texts.iter().any(|t| t.contains(k)));
    let has_en = EN_KWS.iter().any(|k| texts.iter().any(|t| has_ascii_word(t, k)));
    [email.is_starred, email.user_replied, is_sent_draft, is_gov, has_zh, has_en]
        .iter()
        .any(|&v| v)
}

pub fn classify_social(
    email: &RawEmail,
    from_addr: &str,
    from_domain: &str,
    body_clean: &str,
) -> Option<BroadCategory> {
    const SOCIAL_DOMAINS: [&str; 5] = [
        "facebookmail.com", "twitter.com", "linkedin.com", "tumblr.com", "instagram.com",
    ];
    const DM_KWS: [&str; 3] = ["傳送了一則訊息給你", "sent you a message", "direct message"];
    let is_social = email
        .labels
        .iter()
        .any(|l| l.eq_ignore_ascii_case("CATEGORY_SOCIAL"))
        || domain_matches_any(from_domain, &SOCIAL_DOMAINS);
    if !is_social {
        return None;
    }
    let addr = from_addr.trim().to_ascii_lowercase();
    let subj_low = email.subject.to_ascii_lowercase();
    let body_low = body_clean.to_ascii_lowercase();
    let texts = [subj_low.as_str(), body_low.as_str()];
    let is_dm = addr.starts_with("messages@")
        || DM_KWS.iter().any(|k| texts.iter().any(|t| t.contains(k)));
    if is_dm {
        Some(BroadCategory::SocialDm)
    } else {
        Some(BroadCategory::SocialDigest)
    }
}

pub fn classify_hr(email: &RawEmail, from_domain: &str, body_clean: &str) -> Option<BroadCategory> {
    const HR_DOMAINS: [&str; 2] = ["1111.com.tw", "104.com.tw"];
    const HR_KWS: [&str; 4] = ["求職者", "面試", "履歷代碼", "undangan wawancara"];
    const DIGEST_KWS: [&str; 3] = ["配對簡式版", "配對信", "符合條件"];
    let subj_low = email.subject.to_ascii_lowercase();
    let body_low = body_clean.to_ascii_lowercase();
    let texts = [subj_low.as_str(), body_low.as_str()];
    let is_hr = domain_matches_any(from_domain, &HR_DOMAINS)
        || HR_KWS.iter().any(|k| texts.iter().any(|t| t.contains(k)));
    if !is_hr {
        return None;
    }
    if DIGEST_KWS.iter().any(|k| texts.iter().any(|t| t.contains(k))) {
        Some(BroadCategory::HrMatchingDigest)
    } else {
        Some(BroadCategory::HrApplicantReply)
    }
}

pub fn is_system_dev_notice(email: &RawEmail, from_domain: &str, body_clean: &str) -> bool {
    const DEV_DOMAINS: [&str; 5] = [
        "github.com", "gitlab.com", "pypi.org", "crates.io", "gogoro.com",
    ];
    const DOMAIN_PARTS: [&str; 3] = ["jira", "sentry", "circleci"];
    const NOTICE_KWS: [&str; 4] = ["會員驗證", "verify your email", "confirm your email", "登入"];
    let d = from_domain.trim().to_ascii_lowercase();
    if domain_matches_any(&d, &DEV_DOMAINS) || DOMAIN_PARTS.iter().any(|k| d.contains(k)) {
        return true;
    }
    let subj_low = email.subject.to_ascii_lowercase();
    let body_low = body_clean.to_ascii_lowercase();
    let texts = [subj_low.as_str(), body_low.as_str()];
    NOTICE_KWS.iter().any(|k| texts.iter().any(|t| t.contains(k)))
}

pub fn is_promo_newsletter(email: &RawEmail) -> bool {
    const ZH_PROMO: [&str; 10] = [
        "優惠", "特惠", "特價", "折扣", "折價", "現折", "滿額", "周年慶", "限時", "促銷",
    ];
    const EN_PROMO: [&str; 9] = [
        "sale", "off", "deal", "deals", "markdown", "markdowns", "promo", "coupon", "discount",
    ];
    if !email.has_list_unsubscribe && !email.is_bulk_auto {
        return false;
    }
    ZH_PROMO.iter().any(|k| email.subject.contains(k))
        || EN_PROMO.iter().any(|k| has_ascii_word(&email.subject, k))
}

pub fn is_content_newsletter(email: &RawEmail, from_addr: &str, from_domain: &str) -> bool {
    const CONTENT_DOMAINS: [&str; 3] = ["medium.com", "substack.com", "jamesclear.com"];
    const ADDR_PREFIXES: [&str; 4] = ["newsletter@", "news@", "digest@", "healthbeat@"];
    let is_promo_label = email
        .labels
        .iter()
        .any(|l| l.eq_ignore_ascii_case("CATEGORY_PROMOTIONS"));
    let addr = from_addr.trim().to_ascii_lowercase();
    [
        email.has_list_unsubscribe,
        email.is_bulk_auto,
        is_promo_label,
        domain_matches_any(from_domain, &CONTENT_DOMAINS),
        ADDR_PREFIXES.iter().any(|p| addr.starts_with(p)),
    ]
    .iter()
    .any(|&v| v)
}

pub fn is_human_conversation(email: &RawEmail, from_addr: &str) -> bool {
    const REPLY_PREFIXES: [&str; 4] = ["re:", "fwd:", "回覆:", "轉寄:"];
    const AUTO_PREFIXES: [&str; 4] = ["noreply", "no-reply", "notifications", "alerts"];
    if email.is_bulk_auto || email.has_list_unsubscribe {
        return false;
    }
    let subj = email.subject.trim_start().to_ascii_lowercase();
    if REPLY_PREFIXES.iter().any(|p| subj.starts_with(p)) {
        return true;
    }
    let addr = from_addr.to_ascii_lowercase();
    !addr.is_empty() && !AUTO_PREFIXES.iter().any(|p| addr.starts_with(p))
}

pub fn classify_priority_high(
    email: &RawEmail,
    from_addr: &str,
    from_domain: &str,
    body_clean: &str,
) -> Option<BroadCategory> {
    const BOOKING_KWS: [&str; 6] = [
        "訂票確認", "booking confirmation", "訂單資訊", "訂單編號", "機票", "入住",
    ];
    if email.in_spam {
        return Some(BroadCategory::SpamFolder);
    }
    if is_finance_important(email, from_domain, body_clean) {
        return Some(BroadCategory::FinanceImportant);
    }
    if let Some(cat) = classify_social(email, from_addr, from_domain, body_clean) {
        return Some(cat);
    }
    if let Some(cat) = classify_hr(email, from_domain, body_clean) {
        return Some(cat);
    }
    let subj_low = email.subject.to_ascii_lowercase();
    let body_low = body_clean.to_ascii_lowercase();
    let texts = [subj_low.as_str(), body_low.as_str()];
    if BOOKING_KWS.iter().any(|k| texts.iter().any(|t| t.contains(k))) {
        return Some(BroadCategory::BookingOrder);
    }
    None
}

pub fn classify_broad_category(
    email: &RawEmail,
    from_addr: &str,
    from_domain: &str,
    body_clean: &str,
) -> BroadCategory {
    const FINANCE_DOMAIN_KWS: [&str; 4] = ["bank", "cathay", "bok.com.tw", "sec.com.tw"];
    if let Some(cat) = classify_priority_high(email, from_addr, from_domain, body_clean) {
        return cat;
    }
    let d = from_domain.trim().to_ascii_lowercase();
    if FINANCE_DOMAIN_KWS.iter().any(|k| d.contains(k)) {
        return BroadCategory::FinanceRelatedNotice;
    }
    if is_system_dev_notice(email, from_domain, body_clean) {
        return BroadCategory::SystemDevNotice;
    }
    if is_promo_newsletter(email) {
        return BroadCategory::PromoNewsletter;
    }
    if is_content_newsletter(email, from_addr, from_domain) {
        return BroadCategory::ContentNewsletter;
    }
    if is_human_conversation(email, from_addr) {
        return BroadCategory::HumanConversation;
    }
    BroadCategory::Other
}

pub fn triage_email(email: &RawEmail) -> TriageRecord {
    let (from_addr, from_domain) = parse_from_address(&email.from_raw);
    let (after_disclaimer, disclaimer_stripped) = strip_trailing_disclaimer(&email.body_raw);
    let (body_clean, body_truncated) = truncate_utf8_bytes(&after_disclaimer, 65536);
    let (head_snippet, tail_snippet) = extract_head_tail_snippets(&body_clean);
    let category = classify_broad_category(email, &from_addr, &from_domain, &body_clean);
    TriageRecord {
        message_id: email.message_id.clone(),
        thread_id: email.thread_id.clone(),
        from_addr,
        from_domain,
        body_clean,
        disclaimer_stripped,
        body_truncated,
        head_snippet,
        tail_snippet,
        category,
    }
}

pub fn tally_high_category(
    mut summary: CategorySummary,
    category: &BroadCategory,
) -> CategorySummary {
    match category {
        BroadCategory::SpamFolder => summary.spam_folder += 1,
        BroadCategory::FinanceImportant => summary.finance_important += 1,
        BroadCategory::SocialDm => summary.social_dm += 1,
        BroadCategory::SocialDigest => summary.social_digest += 1,
        BroadCategory::HrApplicantReply => summary.hr_applicant_reply += 1,
        BroadCategory::HrMatchingDigest => summary.hr_matching_digest += 1,
        _ => {}
    }
    summary
}

pub fn tally_low_category(
    mut summary: CategorySummary,
    category: &BroadCategory,
) -> CategorySummary {
    match category {
        BroadCategory::BookingOrder => summary.booking_order += 1,
        BroadCategory::FinanceRelatedNotice => summary.finance_related_notice += 1,
        BroadCategory::SystemDevNotice => summary.system_dev_notice += 1,
        BroadCategory::PromoNewsletter => summary.promo_newsletter += 1,
        BroadCategory::ContentNewsletter => summary.content_newsletter += 1,
        BroadCategory::HumanConversation => summary.human_conversation += 1,
        BroadCategory::Other => summary.other += 1,
        _ => {}
    }
    summary
}

pub fn summarize_categories(records: &[TriageRecord]) -> CategorySummary {
    let mut summary = CategorySummary::default();
    summary.total = records.len();
    for rec in records {
        summary = tally_high_category(summary, &rec.category);
        summary = tally_low_category(summary, &rec.category);
    }
    summary
}
