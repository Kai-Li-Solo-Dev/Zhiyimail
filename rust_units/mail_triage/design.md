# mail_triage 設計（v1.1）

## 共用型別
見 `型別.rs`：`BroadCategory`（13 類正交語意分類）、`RawEmail`（derive `Default`）、`TriageRecord`、`CategorySummary`（derive `Default`，含 13 類計數與 `total`）。

## 函式

### validate_email_candidate
- 拿到：`raw: &str`
- 交出：`Option<(String, String)>`（回傳 `Some((addr, domain))` 或 `None`）
- 要做的事：
  - `let trimmed = raw.trim().to_ascii_lowercase();`
  - 若 `trimmed.is_empty()` 或 `trimmed.chars().any(|c| c.is_whitespace())`，回傳 `None`。
  - 以 `trimmed.split('@')` 拆成 `local`、`domain`，若缺少任一段或還有第三段（超過一個 `@`），回傳 `None`。
  - 若 `local.is_empty() || domain.is_empty() || !domain.contains('.') || domain.starts_with('.') || domain.ends_with('.')`，回傳 `None`。
  - 回傳 `Some((trimmed, domain.to_string()))`。
- 例子：`"Promo@Shop.Example.COM"` → `Some(("promo@shop.example.com", "shop.example.com"))`；`"user@localhost"` → `None`；`"a@b@c.com"` → `None`。

### parse_from_address
- 拿到：`from_raw: &str`
- 交出：`(String, String)`（回傳 `(from_addr, from_domain)`，無效時回傳 `(String::new(), String::new())`）
- 要做的事：
  - 掃描 `from_raw.match_indices('<')`：對每個 `<` 的索引 `start`，若 `from_raw[start + 1..].find('>')` 找到 `rel_end`，標記 `found_brackets = true`，對 `&from_raw[start + 1..start + 1 + rel_end]` 呼叫 `validate_email_candidate`，若為 `Some(pair)` 則更新 `last_valid = Some(pair)`（保留最後一組有效 `<...>`，不受顯示名稱含 `@` 或偽造 `<...>` 影響）。
  - 若 `found_brackets` 為真，回傳 `last_valid.unwrap_or_else(|| (String::new(), String::new()))`。
  - 若無成對 `<...>`，走訪 `from_raw.split_whitespace()`，將每個 token 以 `trim_matches(|c: char| matches!(c, '"' | '\'' | ',' | ';'))` 去除外圍標點後呼叫 `validate_email_candidate`，命中第一個有效者即回傳該 `(addr, domain)`。
  - 若皆無效，回傳 `(String::new(), String::new())`。
- 例子：`r#""Alice @ FakeBank" <promo@shop.example.com>"#` → `("promo@shop.example.com", "shop.example.com")`；`"billing@bank.tw"` → `("billing@bank.tw", "bank.tw")`；`"not-an-email"` → `("", "")`。

### strip_trailing_disclaimer
- 拿到：`body: &str`
- 交出：`(String, bool)`（回傳 `(cleaned_body, disclaimer_stripped)`）
- 要做的事：
  - `let normalized = body.replace("\r\n", "\n");`
  - 將 `normalized.split("\n\n")` 中 `!p.trim().is_empty()` 的段落收集成 `paras: Vec<&str>`。
  - 若 `paras.len() < 2`，永不剝離，直接回傳 `(body.to_string(), false)`。
  - 以 `if let Some(&last) = paras.last()` 取得最後一段（禁止索引 panic）。
  - 定義制式免責關鍵詞清單：`["confidentiality notice", "privileged and confidential", "intended solely for the use of", "本郵件僅供指定收件人", "機密資訊", "請立即刪除本郵件"]`。
  - `let lower_last = last.to_ascii_lowercase();`
  - 僅當 `last.len() <= 1200` 且 `keywords.iter().any(|k| lower_last.contains(k))` 時，將 `&paras[..paras.len() - 1]` 以 `"\n\n"` 連接回傳 `(joined, true)`；否則保留原正文回傳 `(body.to_string(), false)`。
- 例子：`"Hello team.\n\nConfidentiality Notice: Do not share."` → `("Hello team.", true)`；`"Confidentiality Notice: only one paragraph."` → `("Confidentiality Notice: only one paragraph.", false)`。

### truncate_utf8_bytes
- 拿到：`text: &str`, `max_bytes: usize`
- 交出：`(String, bool)`（回傳 `(result, truncated)`）
- 要做的事：
  - 若 `text.len() <= max_bytes`，回傳 `(text.to_string(), false)`。
  - 否則令 `let mut end = max_bytes;`，迴圈 `while end > 0 && !text.is_char_boundary(end) { end -= 1; }` 退回最近的合法 UTF-8 字元邊界。
  - 回傳 `(text[..end].to_string(), true)`。
- 例子：`("你好世界", 5)` → `("你", true)`；`("hello", 10)` → `("hello", false)`。

### extract_head_tail_snippets
- 拿到：`body: &str`
- 交出：`(String, String)`（回傳 `(head_snippet, tail_snippet)`）
- 要做的事：
  - 依句末符號 `'.' | '!' | '?' | '。' | '！' | '？' | '\n' | '\r'` 切分 `body`，每段執行 `.trim()` 並過濾 `!s.is_empty()` 收集為 `sentences: Vec<&str>`。
  - `head_raw` 為前最多 2 句（`sentences.iter().take(2).copied().collect::<Vec<_>>().join(" ")`），再截斷至最多 300 個 UTF-8 字元（`head_raw.chars().take(300).collect::<String>()`）。
  - 若 `sentences.len() <= 2`，`tail_snippet` 為 `String::new()`；否則取最後 2 句（`sentences[sentences.len() - 2..].join(" ")`）並截斷至最多 300 個 UTF-8 字元。
  - 回傳 `(head_snippet, tail_snippet)`。
- 例子：`"First. Second! Third? Fourth."` → `("First Second", "Third Fourth")`；`"第一句。第二句！"` → `("第一句 第二句", "")`。

### has_ascii_word
- 拿到：`haystack: &str`, `word: &str`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - 將 `haystack` 與 `word` 以 `to_ascii_lowercase()` 轉小寫，取位元組切片 `hb`、`wb`；若 `wb.is_empty() || wb.len() > hb.len()` 回傳 `false`。
  - 定義邊界閉包 `let is_boundary = |idx: usize| hb.get(idx).map_or(true, |b| !b.is_ascii_alphanumeric() && *b != b'_');`。
  - 回傳 `(0..=hb.len() - wb.len()).any(|i| &hb[i..i + wb.len()] == wb && (i == 0 || is_boundary(i - 1)) && is_boundary(i + wb.len()))`（同時支援單字與含空白的兩詞片語，例如 `"recovery codes"`）。
- 例子：`("Monthly invoice ready", "invoice")` → `true`；`("Two-factor recovery codes", "recovery codes")` → `true`；`("Syntax error", "tax")` → `false`。

### domain_matches_any
- 拿到：`domain: &str`, `targets: &[&str]`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - `let d = domain.trim().to_ascii_lowercase();`
  - 若 `d.is_empty()` 回傳 `false`。
  - 對 `targets` 中每一項 `t`：令 `let target = t.trim().to_ascii_lowercase();`，若 `!target.is_empty()` 且（`d == target` 或 `d.len() > target.len() && d.ends_with(&target) && d.as_bytes().get(d.len() - target.len() - 1) == Some(&b'.')`），回傳 `true`；皆不符合則回傳 `false`。
- 例子：`("staff1.1111.com.tw", &["1111.com.tw"])` → `true`；`("facebookmail.com", &["facebookmail.com"])` → `true`；`("notgithub.com", &["github.com"])` → `false`。

### is_finance_important
- 拿到：`email: &RawEmail`, `from_domain: &str`, `body_clean: &str`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - 若 `email.is_starred || email.user_replied`，回傳 `true`。
  - 若 `email.labels.iter().any(|l| l.eq_ignore_ascii_case("SENT") || l.eq_ignore_ascii_case("DRAFT"))`，回傳 `true`。
  - 政府機關網域檢查：令 `d = from_domain.trim().to_ascii_lowercase()`，若 `[".gov", ".gov.tw"].iter().any(|s| d.ends_with(s)) || d.contains(".gov.")`，回傳 `true`。
  - 檢查中文硬保護詞 `["發票", "收據", "對帳單", "帳單", "報稅", "保單", "合約", "收款確認", "實際支付", "消費授權", "消費彙整", "刷卡消費", "登入成功通知"]` 是否出現在 `email.subject` 或 `body_clean`（`.contains`）。
  - 檢查英文詞界硬保護詞（含複數）`["invoice", "invoices", "receipt", "receipts", "billing", "statement", "statements", "tax", "contract", "contracts", "recovery code", "recovery codes", "backup code", "backup codes"]` 是否出現在 `email.subject` 或 `body_clean`（呼叫 `has_ascii_word`）。
  - 任一命中回傳 `true`，否則回傳 `false`。
- 例子：網域 `"esta.cbp.dhs.gov"` → `true`；主旨含 `"GitHub two-factor recovery codes"` → `true`；主旨含 `"國泰世華消費彙整通知"` → `true`；主旨含 `"Syntax error"` → `false`。

### classify_social
- 拿到：`email: &RawEmail`, `from_addr: &str`, `from_domain: &str`, `body_clean: &str`
- 交出：`Option<BroadCategory>`（非社交信回傳 `None`，私訊回傳 `Some(BroadCategory::SocialDm)`，其餘社交回傳 `Some(BroadCategory::SocialDigest)`）
- 要做的事：
  - 判斷 `is_social = email.labels.iter().any(|l| l.eq_ignore_ascii_case("CATEGORY_SOCIAL")) || domain_matches_any(from_domain, &["facebookmail.com", "twitter.com", "linkedin.com", "tumblr.com", "instagram.com"])`。
  - 若 `!is_social`，回傳 `None`。
  - 令 `addr = from_addr.trim().to_ascii_lowercase()`、`subj_low = email.subject.to_ascii_lowercase()`、`body_low = body_clean.to_ascii_lowercase()`。
  - 定義私訊關鍵詞 `["傳送了一則訊息給你", "sent you a message", "direct message"]`。
  - 若 `addr.starts_with("messages@")` 或私訊關鍵詞任一出現於 `subj_low` 或 `body_low`，回傳 `Some(BroadCategory::SocialDm)`；否則回傳 `Some(BroadCategory::SocialDigest)`。
- 例子：`from_addr="messages@facebookmail.com"` → `Some(BroadCategory::SocialDm)`；`from_addr="groupupdates@facebookmail.com"` → `Some(BroadCategory::SocialDigest)`；`from_addr="info@twitter.com"` → `Some(BroadCategory::SocialDigest)`。

### classify_hr
- 拿到：`email: &RawEmail`, `from_domain: &str`, `body_clean: &str`
- 交出：`Option<BroadCategory>`（非人資信回傳 `None`，配對摘要回傳 `Some(BroadCategory::HrMatchingDigest)`，求職回覆回傳 `Some(BroadCategory::HrApplicantReply)`）
- 要做的事：
  - 令 `subj_low = email.subject.to_ascii_lowercase()`、`body_low = body_clean.to_ascii_lowercase()`。
  - 定義人資關鍵詞 `["求職者", "面試", "履歷代碼", "undangan wawancara"]`。
  - 判斷 `is_hr = domain_matches_any(from_domain, &["1111.com.tw", "104.com.tw"]) || hr_kws.iter().any(|k| subj_low.contains(k) || body_low.contains(k))`。
  - 若 `!is_hr`，回傳 `None`。
  - 定義配對摘要詞 `["配對簡式版", "配對信", "符合條件"]`。
  - 若配對摘要詞任一出現於 `subj_low` 或 `body_low`，回傳 `Some(BroadCategory::HrMatchingDigest)`；否則回傳 `Some(BroadCategory::HrApplicantReply)`。
- 例子：`from_domain="staff1.1111.com.tw"` 求職回覆 → `Some(BroadCategory::HrApplicantReply)`；`from_domain="ms1.1111.com.tw"` 主旨含 `"配對簡式版"` → `Some(BroadCategory::HrMatchingDigest)`。

### is_system_dev_notice
- 拿到：`email: &RawEmail`, `from_domain: &str`, `body_clean: &str`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - `let d = from_domain.trim().to_ascii_lowercase();`
  - 若 `domain_matches_any(&d, &["github.com", "gitlab.com", "pypi.org", "crates.io", "gogoro.com"])`，回傳 `true`。
  - 若 `["jira", "sentry", "circleci"].iter().any(|k| d.contains(k))`，回傳 `true`。
  - 令 `subj_low = email.subject.to_ascii_lowercase()`、`body_low = body_clean.to_ascii_lowercase()`。
  - 若 `["會員驗證", "verify your email", "confirm your email", "登入"].iter().any(|k| subj_low.contains(k) || body_low.contains(k))`，回傳 `true`；否則回傳 `false`。
- 例子：`from_domain="github.com"` → `true`；`from_domain="pypi.org"` → `true`；`from_domain="crates.io"` → `true`；主旨 `"Verify your email address"` → `true`。

### is_promo_newsletter
- 拿到：`email: &RawEmail`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - 若 `!email.has_list_unsubscribe && !email.is_bulk_auto`，回傳 `false`。
  - 檢查中文促銷詞 `["優惠", "特惠", "特價", "折扣", "折價", "現折", "滿額", "周年慶", "限時", "促銷"]` 是否出現在 `email.subject`（`.contains`）。
  - 檢查英文詞界促銷詞 `["sale", "off", "deal", "deals", "markdown", "markdowns", "promo", "coupon", "discount"]` 是否出現在 `email.subject`（呼叫 `has_ascii_word`）。
  - 任一命中回傳 `true`，否則回傳 `false`。
- 例子：`has_list_unsubscribe=true` 且主旨 `"限時優惠 50% off"` → `true`；`has_list_unsubscribe=true` 且主旨 `"Weekly Python Digest"` → `false`；`has_list_unsubscribe=false && is_bulk_auto=false` 且主旨 `"Flash Sale"` → `false`。

### is_content_newsletter
- 拿到：`email: &RawEmail`, `from_addr: &str`, `from_domain: &str`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - 若 `email.has_list_unsubscribe || email.is_bulk_auto`，回傳 `true`。
  - 若 `email.labels.iter().any(|l| l.eq_ignore_ascii_case("CATEGORY_PROMOTIONS"))`，回傳 `true`。
  - 若 `domain_matches_any(from_domain, &["medium.com", "substack.com", "jamesclear.com"])`，回傳 `true`。
  - 令 `addr = from_addr.trim().to_ascii_lowercase()`，若 `["newsletter@", "news@", "digest@", "healthbeat@"].iter().any(|p| addr.starts_with(p))`，回傳 `true`；否則回傳 `false`。
- 例子：`from_domain="substack.com"` → `true`；`from_addr="news@f1.com"` → `true`；帶 `CATEGORY_PROMOTIONS` 的 edX 電子報 → `true`。

### is_human_conversation
- 拿到：`email: &RawEmail`, `from_addr: &str`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - 若 `email.is_bulk_auto || email.has_list_unsubscribe`，回傳 `false`。
  - `let subj = email.subject.trim_start().to_ascii_lowercase();`
  - 若 `subj` 以 `"re:"`、`"fwd:"`、`"回覆:"` 或 `"轉寄:"` 開頭，回傳 `true`。
  - `let addr = from_addr.to_ascii_lowercase();`
  - 若 `!addr.is_empty()` 且 `addr` 不以 `"noreply"`、`"no-reply"`、`"notifications"` 或 `"alerts"` 開頭，回傳 `true`；否則回傳 `false`。
- 例子：`from_addr = "alice@company.com"`, `!is_bulk_auto && !has_list_unsubscribe` → `true`；`from_addr = "noreply@service.com"`, `subject = "Re: Ticket"` → `true`；`from_addr = "noreply@service.com"`, `subject = "Update"` → `false`。

### classify_priority_high
- 拿到：`email: &RawEmail`, `from_addr: &str`, `from_domain: &str`, `body_clean: &str`
- 交出：`Option<BroadCategory>`（命中優先順序 1～5 時回傳 `Some(category)`，否則 `None`）
- 要做的事：
  - 嚴格依序判定前 5 個正交優先層級：
    1. 若 `email.in_spam` → 回傳 `Some(BroadCategory::SpamFolder)`。
    2. 若 `is_finance_important(email, from_domain, body_clean)` → 回傳 `Some(BroadCategory::FinanceImportant)`。
    3. 若 `let Some(cat) = classify_social(email, from_addr, from_domain, body_clean)` → 回傳 `Some(cat)`。
    4. 若 `let Some(cat) = classify_hr(email, from_domain, body_clean)` → 回傳 `Some(cat)`。
    5. 訂票／訂單通知：令 `subj_low = email.subject.to_ascii_lowercase()`、`body_low = body_clean.to_ascii_lowercase()`，若 `["訂票確認", "booking confirmation", "訂單資訊", "訂單編號", "機票", "入住"].iter().any(|k| subj_low.contains(k) || body_low.contains(k))` → 回傳 `Some(BroadCategory::BookingOrder)`。
  - 其餘回傳 `None`。
- 例子：`in_spam=true` → `Some(BroadCategory::SpamFolder)`；`messages@facebookmail.com` → `Some(BroadCategory::SocialDm)`；高鐵／Trip.com／機票 → `Some(BroadCategory::BookingOrder)`；一般電子報 → `None`。

### classify_broad_category
- 拿到：`email: &RawEmail`, `from_addr: &str`, `from_domain: &str`, `body_clean: &str`
- 交出：`BroadCategory`
- 要做的事：
  - 嚴格依序判定 13 類正交優先順序：
    - 先呼叫 `classify_priority_high(email, from_addr, from_domain, body_clean)`（優先順序 1～5）；若為 `Some(cat)`，直接回傳 `cat`。
    - 優先順序 6（金融／券商關聯通知）：令 `d = from_domain.trim().to_ascii_lowercase()`，若 `["bank", "cathay", "bok.com.tw", "sec.com.tw"].iter().any(|k| d.contains(k))` → 回傳 `BroadCategory::FinanceRelatedNotice`。
    - 優先順序 7（開發者／系統帳號通知）：若 `is_system_dev_notice(email, from_domain, body_clean)` → 回傳 `BroadCategory::SystemDevNotice`。
    - 優先順序 8（折扣促銷信）：若 `is_promo_newsletter(email)` → 回傳 `BroadCategory::PromoNewsletter`。
    - 優先順序 9（內容型電子報／訂閱動態）：若 `is_content_newsletter(email, from_addr, from_domain)` → 回傳 `BroadCategory::ContentNewsletter`。
    - 優先順序 10（人類對話）：若 `is_human_conversation(email, from_addr)` → 回傳 `BroadCategory::HumanConversation`。
    - 優先順序 11（其餘）：回傳 `BroadCategory::Other`。
- 例子：`in_spam=true` 且主旨含 `"發票"` → `BroadCategory::SpamFolder`；`messages@facebookmail.com` → `BroadCategory::SocialDm`；`automail@ms1.1111.com.tw` 配對簡式版 → `BroadCategory::HrMatchingDigest`；國泰證券非硬保護信 → `BroadCategory::FinanceRelatedNotice`；無折扣詞 edX 電子報 → `BroadCategory::ContentNewsletter`。

### triage_email
- 拿到：`email: &RawEmail`
- 交出：`TriageRecord`
- 要做的事：
  - 呼叫 `parse_from_address(&email.from_raw)` 取得 `(from_addr, from_domain)`。
  - 呼叫 `strip_trailing_disclaimer(&email.body_raw)` 取得 `(after_disclaimer, disclaimer_stripped)`。
  - 呼叫 `truncate_utf8_bytes(&after_disclaimer, 65536)` 取得 `(body_clean, body_truncated)`。
  - 呼叫 `extract_head_tail_snippets(&body_clean)` 取得 `(head_snippet, tail_snippet)`。
  - 呼叫 `classify_broad_category(email, &from_addr, &from_domain, &body_clean)` 取得 `category`。
  - 回傳組裝完成的 `TriageRecord`（保留 `email.message_id.clone()` 與 `email.thread_id.clone()`）。
- 例子：將含偽造顯示名稱、文末免責聲明與促銷特徵的 `RawEmail` 正規化為單筆 `TriageRecord`。

### tally_high_category
- 拿到：`mut summary: CategorySummary`, `category: &BroadCategory`
- 交出：`CategorySummary`
- 要做的事：
  - 依 `category` 累加高優先 6 類欄位（`SpamFolder` → `spam_folder += 1`、`FinanceImportant` → `finance_important += 1`、`SocialDm` → `social_dm += 1`、`SocialDigest` → `social_digest += 1`、`HrApplicantReply` → `hr_applicant_reply += 1`、`HrMatchingDigest` → `hr_matching_digest += 1`；其餘 `_ => {}`）。
  - 回傳 `summary`。
- 例子：傳入 `CategorySummary::default()` 與 `&BroadCategory::SocialDm` → `social_dm == 1`。

### tally_low_category
- 拿到：`mut summary: CategorySummary`, `category: &BroadCategory`
- 交出：`CategorySummary`
- 要做的事：
  - 依 `category` 累加低優先 7 類欄位（`BookingOrder` → `booking_order += 1`、`FinanceRelatedNotice` → `finance_related_notice += 1`、`SystemDevNotice` → `system_dev_notice += 1`、`PromoNewsletter` → `promo_newsletter += 1`、`ContentNewsletter` → `content_newsletter += 1`、`HumanConversation` → `human_conversation += 1`、`Other` → `other += 1`；其餘 `_ => {}`）。
  - 回傳 `summary`。
- 例子：傳入 `CategorySummary::default()` 與 `&BroadCategory::ContentNewsletter` → `content_newsletter == 1`。

### summarize_categories
- 拿到：`records: &[TriageRecord]`
- 交出：`CategorySummary`
- 要做的事：
  - 建立 `let mut summary = CategorySummary::default();`，設定 `summary.total = records.len();`。
  - 走訪 `records`，依序呼叫 `summary = tally_high_category(summary, &rec.category);` 與 `summary = tally_low_category(summary, &rec.category);`。
  - 回傳 `summary`。
- 例子：空切片 `&[]` → 全為 0 的 `CategorySummary`；含各 1 筆 13 類紀錄 → `total: 13` 且 13 個分類計數皆為 `1`。

## 要求對到哪個函式
- 1（RFC 5322 寄件人位址與網域解析、防偽造）：`validate_email_candidate`、`parse_from_address`、`triage_email`
- 2（文末最後一段制式免責聲明安全剝離）：`strip_trailing_disclaimer`、`triage_email`
- 3（64 KB 全文保護上限與安全 UTF-8 截斷）：`truncate_utf8_bytes`、`triage_email`
- 4（頭尾各 2 句 AI 摘要萃取）：`extract_head_tail_snippets`、`triage_email`
- 5（13 類正交語意大分類與批次統計）：`has_ascii_word`、`domain_matches_any`、`is_finance_important`、`classify_social`、`classify_hr`、`is_system_dev_notice`、`is_promo_newsletter`、`is_content_newsletter`、`is_human_conversation`、`classify_priority_high`、`classify_broad_category`、`triage_email`、`tally_high_category`、`tally_low_category`、`summarize_categories`
- 6（金融／券商關聯通知與純 Rust `std`、相容 `rustc 1.63.0`、複雜度上限）：`classify_priority_high`、`classify_broad_category`、`tally_high_category`、`tally_low_category`、`summarize_categories`、`triage_email`
- 7（開發者／系統帳號通知 `SystemDevNotice`）：`is_system_dev_notice`、`classify_broad_category`、`triage_email`
- 8（折扣促銷信 `PromoNewsletter`）：`is_promo_newsletter`、`classify_broad_category`、`triage_email`
- 9（內容型電子報／訂閱動態 `ContentNewsletter`）：`is_content_newsletter`、`classify_broad_category`、`triage_email`
- 10（人類對話 `HumanConversation`）：`is_human_conversation`、`classify_broad_category`、`triage_email`
- 11（其餘 `Other`）：`classify_broad_category`、`triage_email`
