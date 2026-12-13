# core_verdict 設計（v1.1）

## 共用型別
見 `型別.rs`：`VerdictKind`、`ChannelKind`、`StageKind`、`CoreError`、`EmailInput`（derive `Default`）、`LiveDelta`（derive `Default`）、`EmailVerdict`、`BatchInput`（derive `Default`）、`DomainStats`（derive `Default`）、`BatchOutput`。

## 函式

### has_ascii_word
- 拿到：`haystack: &str`, `word: &str`
- 交出：`bool`（Rust 布林值，回傳 `true` 或 `false`）
- 要做的事：
  - 將 `haystack` 與 `word` 以 `to_ascii_lowercase()` 轉小寫，取位元組切片 `hb`、`wb`；若 `wb.is_empty() || wb.len() > hb.len()` 回傳 `false`。
  - 定義邊界閉包 `let is_boundary = |idx: usize| hb.get(idx).map_or(true, |b| !b.is_ascii_alphanumeric() && *b != b'_');`。
  - 回傳 `(0..=hb.len() - wb.len()).any(|i| &hb[i..i + wb.len()] == wb && (i == 0 || is_boundary(i - 1)) && is_boundary(i + wb.len()))`。
- 例子：`("Big SALE today", "sale")` → `true`；`("Salesforce update", "sale")` → `false`；`("hotpot dinner", "otp")` → `false`；`("ideal choice", "deal")` → `false`。

### extract_context
- 拿到：`text: &str`, `needle: &str`
- 交出：`String`
- 要做的事：
  - 若 `text.is_empty()` 或 `needle.is_empty()` 回傳 `String::new()`。
  - `let lower_text = text.to_ascii_lowercase();`；`let lower_needle = needle.to_ascii_lowercase();`。
  - 以 `lower_text.find(&lower_needle)` 找首次命中的位元組索引 `pos`；若為 `None` 回傳 `String::new()`。
  - `let end = pos + lower_needle.len();`；取 `text[..pos]` 末尾最多 16 個 UTF-8 字元作為 `before`（`text[..pos].chars().rev().take(16).collect::<Vec<_>>().into_iter().rev().collect::<String>()`）、`&text[pos..end]` 作為 `matched`、`text[end..].chars().take(16).collect::<String>()` 作為 `after`。
  - 回傳 `format!("{}{}{}", before, matched, after).trim().to_string()`。
- 例子：`("請見本月電子發票明細", "發票")` → `"請見本月電子發票明細"`；`("hello", "missing")` → `""`。

### is_gov_domain
- 拿到：`domain: &str`
- 交出：`bool`
- 要做的事：
  - `let lower = domain.trim().to_ascii_lowercase();`
  - 回傳 `lower.ends_with(".gov") || lower.ends_with(".gov.tw") || lower.contains(".gov.")`。
- 例子：`"esta.cbp.dhs.gov"` → `true`；`"tax.gov.tw"` → `true`；`"service.gov.uk"` → `true`；`"mygov.com"` → `false`。

### is_finance_domain
- 拿到：`domain: &str`
- 交出：`bool`
- 要做的事：
  - `let lower = domain.trim().to_ascii_lowercase();`
  - 定義銀行／券商網域特徵清單：`let patterns = ["bank", "cathaybk", "cathaysec", "bok.com.tw", "esunbank", "ctbcbank", "fubon", "taishinbank", "sinopac", "yuanta"];`。
  - 回傳 `patterns.iter().any(|p| lower.contains(p))`。
- 例子：`"mail.cathaybk.com.tw"` → `true`；`"edm.cathaysec.com.tw"` → `true`；`"ebok.bok.com.tw"` → `true`；`"shop.example.com"` → `false`。

### has_charge_with_amount
- 拿到：`subject: &str`, `body: &str`
- 交出：`Option<String>`
- 要做的事：
  - `let combined = format!("{} {}", subject, body);`；`let lower = combined.to_ascii_lowercase();`。
  - 檢查前綴貨幣符號 `["nt$", "usd", "twd", "eur", "$", "£", "¥"]` 後接空白與 ASCII 數字（`has_pre`），或後綴 `'元'` 前接空白與 ASCII 數字（`has_post`）；若 `!has_pre && !has_post` 回傳 `None`。
  - 依序檢查 ASCII 扣款／付款動詞清單 `["charged", "paid", "billed", "renewed", "debited"]`（使用 `has_ascii_word(&combined, v)`），再檢查中文扣款／付款動詞清單 `["扣款", "刷卡消費", "刷卡成功", "付款成功", "入帳", "匯款"]`（使用 `combined.contains(v)`），命中第一個即回傳 `Some(v.to_string())`；都未命中回傳 `None`。
- 例子：`("Subscription renewed", "Amount: USD 19.99")` → `Some("renewed")`；`("刷卡消費通知", "金額 500 元")` → `Some("刷卡消費")`；`("Subscription renewed", "Thank you")` → `None`。

### match_keyword_list
- 拿到：`text: &str`, `ascii_words: &[&str]`, `cjk_terms: &[&str]`
- 交出：`Option<String>`
- 要做的事：
  - 依序檢查 `cjk_terms`，若 `text.contains(term)` 立即回傳 `Some(term.to_string())`。
  - 再依序檢查 `ascii_words`，若 `has_ascii_word(text, word)` 立即回傳 `Some(word.to_string())`。
  - 都未命中回傳 `None`。
- 例子：`("本月帳單已出", &["invoice"], &["帳單"])` → `Some("帳單")`；`("Salesforce news", &["sale"], &[])` → `None`。

### find_digit_code_otp
- 拿到：`text: &str`
- 交出：`Option<String>`
- 要做的事：
  - 偵測非標準 OTP 詞形 `<數字> digit code(s)` 與 `<數字>-digit code(s)`（大小寫不敏感，且左右皆須滿足 ASCII 詞界）。
  - `let lower = text.to_ascii_lowercase();`；`let bytes = lower.as_bytes();`；定義閉包 `let is_word = |b: u8| b.is_ascii_alphanumeric() || b == b'_';`。
  - 走訪 `lower.match_indices("digit code")` 的每個 `(pos, _)`：
    - 若 `pos < 2 || !matches!(bytes[pos - 1], b' ' | b'-')`，跳過（`continue`）。
    - 計算右端索引 `let end = pos + 10 + usize::from(bytes.get(pos + 10) == Some(&b's'));`；若 `bytes.get(end).copied().map_or(false, is_word)`，跳過（`continue`）。
    - 從 `bytes[..pos - 1]` 往回找連續數字起點：`let start = bytes[..pos - 1].iter().rposition(|b| !b.is_ascii_digit()).map_or(0, |i| i + 1);`。
    - 若 `start < pos - 1 && (start == 0 || !is_word(bytes[start - 1]))`，立即回傳 `Some(lower[start..end].to_string())`。
  - 都未命中回傳 `None`。
- 例子：`"Your 4 Digit Code is 1234"` → `Some("4 digit code")`；`"Enter your 6-digit codes"` → `Some("6-digit codes")`；`"Use a digit code"` → `None`；`"6-digit coder"` → `None`。

### find_otp_keyword
- 拿到：`subject: &str`, `body: &str`
- 交出：`Option<(String, String)>`（回傳 `Some((matched_field, keyword))`）
- 要做的事：
  - OTP 關鍵字定義：CJK 為 `["驗證碼", "動態密碼"]`，ASCII 為 `["verification code", "verification codes", "one-time code", "otp"]`（刻意不含 `"passcode"`）。
  - 先對 `subject` 呼叫 `match_keyword_list(subject, &ascii, &cjk).or_else(|| find_digit_code_otp(subject))`，若 `Some(kw)` 回傳 `Some(("subject".to_string(), kw))`。
  - 再對 `body` 呼叫 `match_keyword_list(body, &ascii, &cjk).or_else(|| find_digit_code_otp(body))`，若 `Some(kw)` 回傳 `Some(("body_clean".to_string(), kw))`。
  - 否則回傳 `None`。
- 例子：`("您的登入驗證碼", "123456")` → `Some(("subject", "驗證碼"))`；`("Your 4 Digit Code", "1234")` → `Some(("subject", "4 digit code"))`；`("Hotpot dinner", "Your passcode is 1234")` → `None`。

### find_hard_protect_keyword
- 拿到：`subject: &str`, `body: &str`
- 交出：`Option<(String, String, String)>`（回傳 `Some((rule_id, matched_field, keyword))`）
- 要做的事：
  - 依序定義三組規則 `(rule_id, ascii_words, cjk_terms)`（英文詞界支援單複數，並納入台灣金融消費與網銀登入警示）：
    1. `("hard.finance", &["invoice", "invoices", "receipt", "receipts", "billing", "statement", "statements", "tax"], &["發票", "收據", "對帳單", "帳單", "報稅", "所得稅", "保單", "收款確認", "實際支付", "消費授權", "消費彙整", "刷卡消費"])`
    2. `("hard.legal", &["contract", "contracts", "agreement", "agreements"], &["合約", "契約", "訴訟", "律師"])`
    3. `("hard.security", &["recovery code", "recovery codes", "backup code", "backup codes", "password changed"], &["恢復碼", "備用碼", "密碼已變更", "異地登入", "登入成功通知"])`
  - 依序走訪三組規則：先對 `subject` 呼叫 `match_keyword_list`，命中回傳 `Some((rule_id.to_string(), "subject".to_string(), kw))`；否則對 `body` 呼叫 `match_keyword_list`，命中回傳 `Some((rule_id.to_string(), "body_clean".to_string(), kw))`。
  - 若三組皆未命中，呼叫 `has_charge_with_amount(subject, body)`；若 `Some(kw)`，判斷 `subject.to_ascii_lowercase().contains(&kw.to_ascii_lowercase())` 為真則 `field = "subject"` 否則 `"body_clean"`，回傳 `Some(("hard.charge_amount".to_string(), field.to_string(), kw))`。
  - 否則回傳 `None`。
- 例子：`("3月信用卡對帳單", "")` → `Some(("hard.finance", "subject", "對帳單"))`；`("GitHub recovery codes", "")` → `Some(("hard.security", "subject", "recovery codes"))`；`("網銀登入成功通知", "")` → `Some(("hard.security", "subject", "登入成功通知"))`。

### check_pre_gates
- 拿到：`batch: &BatchInput`
- 交出：`Result<(), CoreError>`
- 要做的事：
  - 若 `batch.rule_provenance.trim().is_empty()` → 回傳 `Err(CoreError::EmptyRuleProvenance)`。
  - 若 `batch.emails.len() + batch.unreadable_count != batch.total_input` → 回傳 `Err(CoreError::CoverageMismatch)`。
  - 使用 `std::collections::HashSet` 與 `std::collections::BTreeSet` 走訪 `&batch.emails`，收集所有重複出現的 `e.message_id`；若 `dups` 非空，回傳 `Err(CoreError::DuplicateMessageId(dups.into_iter().collect()))`（已排序去重）。
  - 否則回傳 `Ok(())`。
- 例子：`rule_provenance=""` → `Err(EmptyRuleProvenance)`；`total_input=2` 但 `emails.len()=1, unreadable_count=0` → `Err(CoverageMismatch)`；重複 `"m1"` → `Err(DuplicateMessageId(["m1"]))`。

### make_verdict
- 拿到：`email: &EmailInput`, `kind: VerdictKind`, `channel: ChannelKind`, `gate_id: &str`, `rule_id: &str`, `matched_field: &str`, `matched_context: String`, `gates_passed: Vec<String>`
- 交出：`EmailVerdict`
- 要做的事：
  - 建構並回傳 `EmailVerdict { message_id: email.message_id.clone(), thread_id: email.thread_id.clone(), from_domain: email.from_domain.clone(), kind, channel, spam_rescue_review: false, phishing_suspect: false, gate_id: gate_id.to_string(), rule_id: rule_id.to_string(), matched_field: matched_field.to_string(), matched_context, disclaimer_stripped: email.disclaimer_stripped, body_truncated: email.body_truncated, reconciled_from: None, gates_passed }`。
- 例子：以 `email` 與 `VerdictKind::Undecided` 建構預設 `spam_rescue_review=false`、`phishing_suspect=false`、`reconciled_from=None` 之 `EmailVerdict`。

### check_integrity
- 拿到：`email: &EmailInput`
- 交出：`Option<EmailVerdict>`
- 要做的事：
  - 建立依序檢查陣列 `checks`（7 項）：
    1. `(email.parse_error, "integrity.parse_error", "parse_error")`
    2. `(email.body_extraction_failed, "integrity.body_extraction_failed", "body_extraction_failed")`
    3. `(email.body_truncated, "integrity.body_truncated", "body_truncated")`
    4. `(email.message_id.trim().is_empty(), "integrity.empty_message_id", "message_id")`
    5. `(email.from_addr.trim().is_empty(), "integrity.empty_from_addr", "from_addr")`
    6. `(email.subject.trim().is_empty(), "integrity.empty_subject", "subject")`
    7. `(email.age_days < 0, "integrity.negative_age", "age_days")`
  - 找出第一個 `hit == true` 的項目；若無則回傳 `None`。
  - 若命中，`ctx` 在 `field == "age_days"` 時為 `email.age_days.to_string()`，其餘為 `String::new()`；回傳 `Some(make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.integrity", rule, field, ctx, vec![]))`。
- 例子：`parse_error=true` → `Some(Undecided, gate_id="gate.v1.integrity", rule_id="integrity.parse_error")`；欄位皆正常 → `None`。

### apply_spam_protection
- 拿到：`email: &EmailInput`, `rule_id: &str`, `field: &str`, `ctx: String`, `is_permanent_flag: bool`
- 交出：`EmailVerdict`
- 要做的事：
  - `let passed = vec!["gate.v1.integrity".to_string()];`
  - 若 `!is_permanent_flag && email.in_spam && email.auth_status == "fail"`：呼叫 `make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.hard_protect", rule_id, field, ctx, passed)`，設 `v.phishing_suspect = true;` 並回傳 `v`。
  - 否則呼叫 `make_verdict(email, VerdictKind::Block, ChannelKind::None, "gate.v1.hard_protect", rule_id, field, ctx, passed)`，設 `v.spam_rescue_review = email.in_spam && email.auth_status != "fail";` 並回傳 `v`。
- 例子：`in_spam=true, auth_status="fail", is_permanent_flag=false` → `Undecided` + `phishing_suspect=true`；`in_spam=true, auth_status="pass", is_permanent_flag=false` → `Block` + `spam_rescue_review=true`。

### check_hard_protect
- 拿到：`email: &EmailInput`, `min_age_days: i32`
- 交出：`Option<EmailVerdict>`
- 要做的事：
  - 1. 永久保護旗標：用 `let sent_draft = email.labels.iter().find(|l| *l == "SENT" || *l == "DRAFT");` 建立 3 項陣列 `[(email.is_starred, "hard.starred", "is_starred", "true"), (email.user_replied, "hard.user_replied", "user_replied", "true"), (sent_draft.is_some(), "hard.sent_or_draft", "labels", sent_draft.map_or("", |s| s.as_str()))]`，以 `.iter().find(|(hit, _, _, _)| *hit)` 取第一項命中，直接回傳 `Some(apply_spam_protection(email, rule, field, ctx.to_string(), true))`。
  - 2. 政府機關網域無例外硬保護（v1.1）：若 `is_gov_domain(&email.from_domain)`，直接回傳 `Some(apply_spam_protection(email, "hard.gov_domain", "from_domain", email.from_domain.clone(), false))`（即使過期 OTP 也不放行；若 `in_spam && auth_status == "fail"` 由 `apply_spam_protection` 轉為 `Undecided` + `phishing_suspect=true`）。
  - 3. 近期 OTP 與硬保護關鍵字合併查找：`let text_hit = (email.age_days <= min_age_days).then(|| find_otp_keyword(&email.subject, &email.body_clean).map(|(f, kw)| ("hard.recent_otp".to_string(), f, kw))).flatten().or_else(|| find_hard_protect_keyword(&email.subject, &email.body_clean));`。若 `Some((rule, field, kw))`，取對應欄位原文（`if field == "subject" { &email.subject } else { &email.body_clean }`）呼叫 `extract_context(src, &kw)`，回傳 `Some(apply_spam_protection(email, &rule, &field, ctx, false))`。
  - 4. 未命中保護但 `email.in_spam`：以 `email.in_spam.then(|| make_verdict(email, VerdictKind::Pass, ChannelKind::SpamConfirmTrash, "gate.v1.spam_channel", "spam.confirm_trash", "in_spam", "true".to_string(), vec!["gate.v1.integrity".to_string()]))` 回傳（否則 `None`）。
- 例子：`labels=["SENT"]` → `Some(Block, "hard.sent_or_draft")`；`from_domain="esta.cbp.dhs.gov"` 且為過期 OTP → `Some(Block, "hard.gov_domain")`；`in_spam=true` 且無保護詞 → `Some(Pass, ChannelKind::SpamConfirmTrash, "gate.v1.spam_channel")`。

### check_conflict
- 拿到：`email: &EmailInput`, `min_age_days: i32`
- 交出：`Option<EmailVerdict>`
- 要做的事：
  - `let passed = vec!["gate.v1.integrity".to_string(), "gate.v1.hard_protect".to_string()];`
  - 文件／壓縮附件副檔名清單：`[".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".7z", ".rar", ".csv", ".ics", ".pem", ".key"]`。若 `email.attachment_exts` 中有任一項轉小寫（`to_ascii_lowercase()`）後在此清單內，取第一個命中原字串 `ext`，回傳 `Some(make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.conflict", "conflict.doc_attachment", "attachment_exts", ext.clone(), passed))`。
  - 若 `email.auth_status == "fail"`，建立 `mut v = make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.conflict", "conflict.inbox_auth_fail", "auth_status", "fail".to_string(), passed)`，設 `v.phishing_suspect = true;`，回傳 `Some(v)`。
  - 若 `email.age_days < min_age_days`，回傳 `Some(make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.conflict", "conflict.too_recent", "age_days", email.age_days.to_string(), passed))`。
  - 否則回傳 `None`。
- 例子：`attachment_exts=[".pdf"]` → `Some(Undecided, "conflict.doc_attachment")`；`auth_status="fail"` → `Some(Undecided, phishing_suspect=true, "conflict.inbox_auth_fail")`。

### check_clear_pass
- 拿到：`email: &EmailInput`, `min_age_days: i32`
- 交出：`EmailVerdict`
- 要做的事：
  - `let passed = vec!["gate.v1.integrity".to_string(), "gate.v1.hard_protect".to_string(), "gate.v1.conflict".to_string()];`
  - `let auth_ok = email.auth_status == "pass";`
  - 1. 過期 OTP：`let otp_hit = (email.age_days > min_age_days && email.is_bulk_auto && auth_ok).then(|| find_otp_keyword(&email.subject, &email.body_clean)).flatten();`。若 `Some((field, kw))`，取對應欄位原文呼叫 `extract_context`，回傳 `make_verdict(email, VerdictKind::Pass, ChannelKind::ExpiredOtp, "gate.v1.clear_pass", "pass.expired_otp", &field, ctx, passed)`。
  - 2. 純促銷放行（v1.1 收緊：移除 `CATEGORY_PROMOTIONS` 自動放行與 `"newsletter"`；嚴禁包含 `unsubscribe`/`取消訂閱`/`退訂` 及獨立 `"off"`/`"save"`/`"offer"`；只放行主旨命中正向促銷詞者，並攔截金融網域）：
    - `promo_cjk = ["優惠", "特惠", "特價", "折扣", "折價", "現折", "滿額", "周年慶", "週年慶", "限時", "促銷", "特賣", "免運", "早鳥", "新品上市", "領券"]`
    - `promo_ascii = ["sale", "discount", "promo", "promotion", "deal", "deals", "markdown", "markdowns", "coupon", "clearance"]`
    - `let bulk_ok = (email.has_list_unsubscribe || email.is_bulk_auto) && auth_ok;`
    - 若 `bulk_ok`，先以 `match_keyword_list(&email.subject, &promo_ascii, &promo_cjk)` 檢查主旨；若未命中再以大小寫不敏感檢查 `"% off"`（且右側下一個位元組不存在或非 ASCII 字母數字）作為 `Some("% off".to_string())`。
    - 若命中 `Some(kw)`：若 `is_finance_domain(&email.from_domain)`，回傳 `make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.clear_pass", "conflict.finance_domain_promo", "from_domain", email.from_domain.clone(), passed)`；否則回傳 `make_verdict(email, VerdictKind::Pass, ChannelKind::PromoMarketing, "gate.v1.clear_pass", "pass.bulk_promo_signal", "subject", extract_context(&email.subject, &kw), passed)`。
  - 3. 其餘一律回傳 `make_verdict(email, VerdictKind::Undecided, ChannelKind::None, "gate.v1.default_undecided", "default.undecided", "", String::new(), passed)`。
- 例子：主旨 `"限時優惠 50%"` 或 `"Spring 30% OFF"` + `has_list_unsubscribe=true` + `auth_status="pass"` → `Pass (PromoMarketing)`；`from_domain="mail.cathaybk.com.tw"` + 主旨 `"限時優惠"` → `Undecided ("conflict.finance_domain_promo")`；僅有 `CATEGORY_PROMOTIONS` 標籤而主旨無促銷詞 → `Undecided`。

### evaluate_email
- 拿到：`email: &EmailInput`, `min_age_days: i32`
- 交出：`EmailVerdict`
- 要做的事：
  - 若 `let Some(v) = check_integrity(email) { return v; }`
  - 若 `let Some(v) = check_hard_protect(email, min_age_days) { return v; }`
  - 若 `let Some(v) = check_conflict(email, min_age_days) { return v; }`
  - 回傳 `check_clear_pass(email, min_age_days)`。
- 例子：`m001` 促銷信 → `Pass (PromoMarketing)`；`m024` 機票確認帶退訂 → `Undecided`；`esta.cbp.dhs.gov` 過期驗證碼 → `Block ("hard.gov_domain")`；`cathaysec.com.tw` 促銷信 → `Undecided ("conflict.finance_domain_promo")`。

### collect_protected_threads
- 拿到：`verdicts: &[EmailVerdict]`, `live_deltas: &[LiveDelta]`
- 交出：`(Vec<String>, Vec<String>, Vec<String>)`（回傳 `(delta_threads, delta_message_ids, verdict_threads)`，三者皆已排序去重且不含空字串）
- 要做的事：
  - 建立三個 `std::collections::BTreeSet<String>`：`delta_threads`、`delta_msgs` 與 `verdict_threads`。
  - 走訪 `live_deltas`：若 `d.added_starred || d.added_replied || !d.added_labels.is_empty()`，則在 `!d.thread_id.is_empty()` 時將 `d.thread_id.clone()` 插入 `delta_threads`，在 `!d.message_id.is_empty()` 時將 `d.message_id.clone()` 插入 `delta_msgs`（確保 `thread_id` 為空時仍可透過 `message_id` 保護該信）。
  - 走訪 `verdicts`：若 `!v.thread_id.is_empty() && v.kind != VerdictKind::Pass`，將 `v.thread_id.clone()` 插入 `verdict_threads`。
  - 回傳 `(delta_threads.into_iter().collect(), delta_msgs.into_iter().collect(), verdict_threads.into_iter().collect())`。
- 例子：同串 `t1` 含一封 `Block`、且 `live_deltas` 含 `LiveDelta { message_id: "m9", thread_id: "", added_starred: true }` → `([], ["m9"], ["t1"])`。

### compute_domain_stats
- 拿到：`emails: &[EmailInput]`, `verdicts: &[EmailVerdict]`
- 交出：`Vec<DomainStats>`
- 要做的事：
  - 建立 `std::collections::BTreeMap<String, DomainStats>`（確保最終結果依小寫 `domain` 字典序排列）。
  - 走訪 `emails.iter().zip(verdicts.iter())`：
    - 將 `v.from_domain.to_ascii_lowercase()` 作為鍵 `domain`，取得或建立預設項目（`DomainStats { domain: domain.clone(), auth_all_pass: true, ..Default::default() }`）。
    - `entry.total += 1;`
    - `entry.pass_promo += usize::from(v.kind == VerdictKind::Pass && v.channel == ChannelKind::PromoMarketing);`
    - `entry.block += usize::from(v.kind == VerdictKind::Block);`
    - `entry.undecided += usize::from(v.kind == VerdictKind::Undecided);`
    - `entry.in_spam += usize::from(e.in_spam);`
    - `entry.auth_all_pass &= e.auth_status == "pass";`
  - 回傳 `map.into_iter().map(|(_, s)| s).collect()`。
- 例子：`shop.tw` 與 `Shop.TW` 會合併為單一 `"shop.tw"` 統計項目。

### reconcile_and_finalize
- 拿到：`batch: BatchInput`, `min_age_days: i32`
- 交出：`Result<BatchOutput, CoreError>`
- 要做的事：
  - 先呼叫 `check_pre_gates(&batch)?;`。
  - `let mut verdicts: Vec<EmailVerdict> = batch.emails.iter().map(|e| evaluate_email(e, min_age_days)).collect();`
  - `let (d_threads, d_msgs, v_threads) = collect_protected_threads(&verdicts, &batch.live_deltas);`
  - 走訪 `v in &mut verdicts`：
    - 若 `v.kind != VerdictKind::Pass { continue; }`
    - `let prov = v.channel != ChannelKind::SpamConfirmTrash;`
    - `let hit_delta = d_msgs.contains(&v.message_id) || (prov && d_threads.contains(&v.thread_id));`
    - `let hit_thread = prov && v_threads.contains(&v.thread_id);`
    - 若 `!hit_delta && !hit_thread { continue; }`
    - 翻轉：`v.kind = VerdictKind::Block;`、`v.channel = ChannelKind::None;`、`v.gate_id = "gate.v1.reconcile".to_string();`、`v.rule_id = if hit_delta { "reconcile.live_delta_conflict" } else { "reconcile.thread_protected" }.to_string();`、`v.reconciled_from = Some("Pass".to_string());`。
  - 計算統計：`let pass_count = verdicts.iter().filter(|v| v.kind == VerdictKind::Pass).count();`、`let block_count = verdicts.iter().filter(|v| v.kind == VerdictKind::Block).count();`、`let undecided_count = verdicts.len() - pass_count - block_count;`。
  - 若 `batch.scan_complete` 為真，`stage = StageKind::Finalized` 且 `domain_stats = compute_domain_stats(&batch.emails, &verdicts)`；否則 `stage = StageKind::Staged` 且 `domain_stats = Vec::new()`。
  - 回傳 `Ok(BatchOutput { stage, evaluated: verdicts.len(), pass_count, block_count, undecided_count, verdicts, domain_stats })`。
- 例子：跨片同 `thread_id="t017"` 促銷信與回覆信 → 促銷信翻轉為 `Block`；空 `thread_id` 兩封信互不污染，但 `LiveDelta.message_id` 命中時仍翻轉為 `Block`；`scan_complete=false` → `StageKind::Staged` 且 `domain_stats=[]`。

## Requirement Coverage
- 1: has_ascii_word, extract_context, is_gov_domain, is_finance_domain, has_charge_with_amount, match_keyword_list, find_digit_code_otp, find_otp_keyword, find_hard_protect_keyword
- 2: check_pre_gates
- 3: make_verdict, check_integrity, apply_spam_protection, check_hard_protect, check_conflict, check_clear_pass, evaluate_email
- 4: collect_protected_threads, compute_domain_stats, reconcile_and_finalize
