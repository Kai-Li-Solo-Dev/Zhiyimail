# core_verdict 規格書（v1.1）

## 目標
`zhiyimail` 的 Fail-Closed、確定性、零 I/O 純 `std` Rust 最終確認核心圈（`rust_units/core_verdict/`）。
負責：
1. **Pre-gates（`check_pre_gates`）**：驗證 `rule_provenance` 非空、封閉覆蓋率（`total_input == evaluated + unreadable`）、與無重複 `message_id`（失敗回傳 `CoreError`，絕不 panic）。
2. **逐信 4 關依序管線（`evaluate_email`）**：Gate 1 完整性 → Gate 2 全文硬保護（含 `.gov` 無例外保護、英文單複數詞界、台灣金融消費與網銀登入警示、非標準 `N digit code` OTP）與 SPAM 獨立通道 → Gate 3 衝突與釣魚檢查 → Gate 4 收緊正向放行（`expired_otp` 或主旨明確促銷詞且非金融網域；移除單靠 `CATEGORY_PROMOTIONS` 自動放行）；其餘一律落 `UNDECIDED`，每筆必附完整 `DecisionTrace`。
3. **跨片標記性增減對帳與封口（`reconcile_and_finalize`）**：合併多切片與寫回前並發增量（`live_deltas`），對同 `thread_id` 出現 `BLOCK`/`UNDECIDED` 或新星號／新回覆者將同串暫定 `PASS` 翻轉為 `BLOCK`（記錄 `reconciled_from`），並依 `scan_complete` 決定輸出 `Staged` 或 `Finalized`（僅 `Finalized` 產出網域安全統計）。

## 資料型別（`型別.rs`，純 Rust `std`）
- `VerdictKind`: `Pass`, `Block`, `Undecided`
- `ChannelKind`: `PromoMarketing`, `ExpiredOtp`, `SpamConfirmTrash`, `None`
- `StageKind`: `Staged`, `Finalized`
- `CoreError`: `EmptyRuleProvenance`, `CoverageMismatch`, `DuplicateMessageId(Vec<String>)`
- `EmailInput`: `{ message_id: String, thread_id: String, from_addr: String, from_domain: String, age_days: i32, labels: Vec<String>, in_spam: bool, auth_status: String, is_starred: bool, user_replied: bool, attachment_exts: Vec<String>, has_list_unsubscribe: bool, is_bulk_auto: bool, subject: String, body_clean: String, disclaimer_stripped: bool, body_truncated: bool, body_extraction_failed: bool, parse_error: bool }`
- `LiveDelta`: `{ message_id: String, thread_id: String, added_starred: bool, added_replied: bool, added_labels: Vec<String> }`
- `EmailVerdict`: `{ message_id: String, thread_id: String, from_domain: String, kind: VerdictKind, channel: ChannelKind, spam_rescue_review: bool, phishing_suspect: bool, gate_id: String, rule_id: String, matched_field: String, matched_context: String, disclaimer_stripped: bool, body_truncated: bool, reconciled_from: Option<String>, gates_passed: Vec<String> }`
- `BatchInput`: `{ rule_provenance: String, total_input: usize, unreadable_count: usize, scan_complete: bool, emails: Vec<EmailInput>, live_deltas: Vec<LiveDelta> }`
- `DomainStats`: `{ domain: String, total: usize, pass_promo: usize, block: usize, undecided: usize, in_spam: usize, auth_all_pass: bool }`
- `BatchOutput`: `{ stage: StageKind, evaluated: usize, pass_count: usize, block_count: usize, undecided_count: usize, verdicts: Vec<EmailVerdict>, domain_stats: Vec<DomainStats> }`

## 要求（每個函式須滿足 Rust 簡單度上限：CC <= 10、巢狀 <= 3、非空行 <= 40）
1. **輔助與詞界匹配原語**：
   - `has_ascii_word(haystack: &str, word: &str) -> bool`：大小寫不敏感的 ASCII 詞界匹配（避免 `sale` 撞 `Salesforce`、`deal` 撞 `ideal`、`otp` 撞 `hotpot`）；英文關鍵字表須同時支援常見複數詞形（`recovery code`/`recovery codes`、`backup code`/`backup codes`、`invoice`/`invoices`、`receipt`/`receipts`、`statement`/`statements`、`contract`/`contracts`、`agreement`/`agreements`、`verification code`/`verification codes`、`deal`/`deals`、`markdown`/`markdowns`）。
   - `extract_context(text: &str, needle: &str) -> String`：回傳命中詞前後最多 16 字元的安全 UTF-8 上下文片段供 `DecisionTrace` 除錯。
   - `has_charge_with_amount(subject: &str, body: &str) -> Option<String>`：支援主旨與全文跨欄位偵測「扣款／付款動詞（`charged`/`paid`/`billed`/`renewed`/`debited`/`扣款`/`刷卡消費`/`刷卡成功`/`付款成功`/`入帳`/`匯款`）＋ 貨幣金額（`$`/`NT$`/`USD`/`TWD`/`EUR`/`£`/`¥` 接數字，或數字接 `元`）」。
   - `is_gov_domain(domain: &str) -> bool`：大小寫不敏感判斷網域是否為 `.gov`、`.gov.tw` 結尾或包含 `.gov.`。
   - `is_finance_domain(domain: &str) -> bool`：大小寫不敏感判斷網域是否屬銀行／券商網域（包含 `bank`、`cathaybk`、`cathaysec`、`bok.com.tw`、`esunbank`、`ctbcbank`、`fubon`、`taishinbank`、`sinopac`、`yuanta`）。
2. **Pre-gates（`check_pre_gates`）**：
   - `rule_provenance.trim().is_empty()` → `Err(CoreError::EmptyRuleProvenance)`。
   - `batch.emails.len() + batch.unreadable_count != batch.total_input` → `Err(CoreError::CoverageMismatch)`。
   - 存在重複 `message_id` → `Err(CoreError::DuplicateMessageId(sorted_dups))`。
3. **4 關依序逐信判定（`check_integrity`、`check_hard_protect`、`check_conflict`、`check_clear_pass`、`evaluate_email`）**：
   - Gate 1 (`check_integrity`)：`parse_error`、`body_extraction_failed`、`body_truncated`、或 `message_id`/`from_addr`/`subject` 為空、或 `age_days < 0` → `Undecided`（`gate.v1.integrity`）。
   - Gate 2 (`check_hard_protect`)：
     - 永久保護旗標：`is_starred`、`user_replied`、`labels` 含 `"SENT"` 或 `"DRAFT"` → `Block`（若 `in_spam && auth_status != "fail"` 則 `spam_rescue_review = true`）。
     - **政府機關網域無例外硬保護**：`is_gov_domain(&email.from_domain)` → 若 `in_spam && auth_status == "fail"` 改 `Undecided` + `phishing_suspect = true`，否則一律 `Block`（`rule_id = "hard.gov_domain"`，即使為過期驗證碼亦不放行）。
     - 近期 OTP（`驗證碼`/`動態密碼`/`verification code`/`verification codes`/`one-time code`/`otp` 或 `<數字> digit code`/`<數字>-digit code`（支援 `digit codes` 複數），具詞界且不含 `passcode`，`age_days <= min_age_days`）→ `Block`（若 `in_spam && auth_status == "fail"` 改 `Undecided` + `phishing_suspect = true`）。
     - 硬保護關鍵字（全文＋主旨掃描）：
       - 金融：`發票`/`收據`/`對帳單`/`帳單`/`報稅`/`所得稅`/`保單`/`收款確認`/`實際支付`/`消費授權`/`消費彙整`/`刷卡消費`/`invoice`/`invoices`/`receipt`/`receipts`/`billing`/`statement`/`statements`/`tax`。
       - 法務：`合約`/`契約`/`訴訟`/`律師`/`contract`/`contracts`/`agreement`/`agreements`。
       - 永久安全：`恢復碼`/`備用碼`/`密碼已變更`/`異地登入`/`登入成功通知`/`recovery code`/`recovery codes`/`backup code`/`backup codes`/`password changed`。
       - 跨欄位 `has_charge_with_amount`。
       - 命中時若 `in_spam && auth_status == "fail"` 判 `Undecided` + `phishing_suspect = true`，否則 `Block`（若 `in_spam` 則 `spam_rescue_review = true`）。
     - 未命中保護但 `in_spam == true` → 獨立路由為 `Pass` + `ChannelKind::SpamConfirmTrash`（`gate.v1.spam_channel`，永不進 `PromoMarketing`）。
   - Gate 3 (`check_conflict`)：
     - 含文件附件副檔名（`.pdf`/`.doc`/`.docx`/`.xls`/`.xlsx`/`.zip`/`.7z`/`.rar`/`.csv`/`.ics`/`.pem`/`.key`，忽略 `.png`/`.jpg` 內嵌圖）→ `Undecided`（`conflict.doc_attachment`）。
     - `auth_status == "fail"`（落入收件匣的疑似釣魚信）→ `Undecided` + `phishing_suspect = true`（`conflict.inbox_auth_fail`）。
     - `age_days <= min_age_days`（或 `< min_age_days`；維持預設 30 天保護）→ `Undecided`（`conflict.too_recent`）。
   - Gate 4 (`check_clear_pass`，v1.1 收緊)：
     - 過期 OTP：`age_days > min_age_days && is_bulk_auto && auth_status == "pass"` 且命中 OTP（含 `<數字> digit code(s)`）→ `Pass` + `ChannelKind::ExpiredOtp`。
     - 純促銷放行：`(has_list_unsubscribe || is_bulk_auto) && auth_status == "pass"` 且 **正向促銷詞明確命中主旨（`subject`）**（中文：`優惠`/`特惠`/`特價`/`折扣`/`折價`/`現折`/`滿額`/`周年慶`/`限時`/`促銷`；英文具詞界：`sale`/`off`/`deal`/`deals`/`markdown`/`markdowns`/`promo`/`coupon`/`discount`，不含 `unsubscribe/取消訂閱/退訂`）：
       - 若 `is_finance_domain(&email.from_domain)` → 攔截改落 `Undecided`（`rule_id = "conflict.finance_domain_promo"`）。
       - 否則 → `Pass` + `ChannelKind::PromoMarketing`。
     - **不再單靠 `CATEGORY_PROMOTIONS` 標籤自動放行無折扣詞之內容電子報**；其餘一律落 `Undecided`（`gate.v1.default_undecided`）。
4. **跨片標記性增減對帳與封口（`reconcile_and_finalize`）**：
   - 先過 `check_pre_gates`；逐封跑 `evaluate_email`。
   - 收集所有「須保護的 `thread_id`」（該串任一封為 `Block` 或 `Undecided`，或 `live_deltas` 中出現 `added_starred` / `added_replied` / 新增標籤）。
   - 將同串內所有暫定 `Pass`（`PromoMarketing` 或 `ExpiredOtp`）翻轉為 `Block`，記錄 `reconciled_from = Some("Pass")` 與 `rule_id = "reconcile.thread_protected"`（或 `"reconcile.live_delta_conflict"`）。
   - `scan_complete == true` 輸出 `StageKind::Finalized` 並彙總 `domain_stats`（按 `domain` 排序）；`scan_complete == false` 輸出 `StageKind::Staged` 且 `domain_stats` 為空。

## 範圍與邊界
- 純邏輯零 I/O、零網路、零外部 crate（僅 Rust `std`）。
- 絕不呼叫 LLM、絕不直接修改信箱。
