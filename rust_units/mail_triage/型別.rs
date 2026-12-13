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
