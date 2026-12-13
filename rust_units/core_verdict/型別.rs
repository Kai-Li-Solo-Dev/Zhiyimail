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
