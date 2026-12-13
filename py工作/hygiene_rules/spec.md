# hygiene_rules 規格書（v1.1）

## 原話與終點
對應 `結構圖.md` 單元 3：`hygiene_rules`（語言：python｜依賴：無）。
純邏輯零 I/O 模組，承接 Rust 核心輸出的 JSON 判決與正交語意大分類資料，負責：
1. 第二步小分類細拆（`build_subclusters`）；
2. **人機共用 `UNDECIDED` 三層決策卡（`build_decision_cards`，v1.1 新增）**；
3. **防共用通知帳號誤封之三類分離式收信建議（`build_hygiene_recommendations`，v1.1 強化）**；
4. 合流人類整批授權且強制零 `BLOCK` 重疊不變量之 SHA-256 `plan_hash` 差量清理計畫（`build_cleanup_plan`、`verify_plan_hash`）。

## 範圍與邊界
- **範圍內**：純 Python 標準函式庫零 I/O 小分類細拆、人機決策卡、三類分離式收信建議與帶 SHA-256 `plan_hash` 之差量清理計畫建置與驗章。
- **範圍外**：不讀寫磁碟或網路 API、不呼叫 LLM、絕不產出整組覆寫標籤或永久刪除指令。

## 要求
1. **第二步小分類細拆（`build_subclusters`）**：
   - 接收 `records: list[dict]` 與 `target_category: str`（空字串表示不篩選，非空僅保留 `category == target_category`）。
   - 依 `(from_domain.lower(), int(year), bool(has_list_unsubscribe))` 分組，每組輸出 `subcluster_id`、`category`、`from_domain`、`year`、`has_list_unsubscribe`、`count`、`pass_count`、`block_count`、`undecided_count`、`sample_subjects`（最多前 3 筆不重複主旨）、`message_ids`（排序後字串清單），依 `(-count, from_domain, year)` 確定性排序。

2. **人機共用 `UNDECIDED` 三層決策卡（`build_decision_cards`，v1.1 新增）**：
   - 接收 `records: list[dict]` 與選用 `domain_stats: list[dict] | None = None`。
   - 僅納入試圖交由人機決策之 `kind == "Undecided"` 紀錄，依 `(category, sender)` 分組（`sender` 取小寫 `from_addr`，若無則回退小寫 `from_domain`）。
   - 確定性指派 `review_tier`：
     - `TIER_1_BATCH_ARCHIVE`：`category` 為 `SocialDigest`、`HrMatchingDigest`、`ContentNewsletter`
     - `TIER_2_SEMANTIC_SPLIT`：`category` 為 `HrApplicantReply`、`SocialDm`、`FinanceRelatedNotice`
     - `TIER_3_KEEP_OR_INSPECT`：其餘所有分類（如 `BookingOrder`、`SystemDevNotice`、`HumanConversation`、`Other`）
   - 標記 `dual_purpose_warning: bool`：當 `sender` 的 `@` 前 local-part 屬於通用通知前綴（`notice`、`no-reply`、`noreply`、`service`、`eservice`、`info`、`support`、`automail`），或 `domain_stats` 中該網域 `block_count > 0` 時為 `True`。
   - 標記 `has_doc_attachment: bool`：群組內任一筆紀錄之 `attachment_exts`（或 `attachments`）含文件／壓縮副檔名（`pdf`/`doc`/`docx`/`xls`/`xlsx`/`zip`/`7z`/`rar`/`csv`/`ics`/`pem`/`key`，忽略前導 `.` 與大小寫）時為 `True`。
   - 依 `(tier_rank, -count, category, sender)` 確定性排序（`TIER_1` rank=1、`TIER_2` rank=2、`TIER_3` rank=3），並依序配發 `card_id`（`"CARD-01"`, `"CARD-02"`, ...），每張卡含：`card_id`, `category`, `sender`, `from_domain`, `count`, `year_span`（如 `"2025"` 或 `"2021-2025"`）, `has_doc_attachment`, `dual_purpose_warning`, `review_tier`, `sample_subjects`（最多前 3 筆不重複主旨）, `message_ids`（排序後清單）。

3. **退訂目標安全驗證（`validate_unsubscribe_target`）**：
   - 僅接受安全協定：`https://`（有效主機名含 `.`，無空白或控制字元）或 `mailto:`（單一 `@` 且 `@` 後網域含 `.`，無空白或控制字元）；拒絕 `http://`、`javascript:`、`data:`、空字串或含空白／控制字元字串。

4. **嚴格分離三類收信建議（`build_hygiene_recommendations`，v1.1 強化）**：
   - 接收 `stage: str`、`scan_complete: bool`、`records: list[dict]`、`domain_stats: list[dict]`、`min_pass_count: int = 2`。
   - **`unsubscribe_targets`**：僅納入 `kind == "Pass"`、`channel == "PromoMarketing"`、`in_spam == False`、`auth_status == "pass"` 且 `validate_unsubscribe_target(unsubscribe_url)` 為真的紀錄；依 `(from_domain.lower(), unsubscribe_url)` 去重累計。
   - **`auto_archive_domain_filters`**：
     - **Fail-Closed 封口閘門**：`stage != "Finalized"` 或 `scan_complete is not True` → 回傳 `[]`。
     - 封口完成時，篩選 `domain_stats` 同時滿足：`block_count == 0`、`undecided_count == 0`、`in_spam == 0`、`auth_all_pass is True`、`pass_count >= min_pass_count`（缺鍵即排除）、`from_domain.lower()` 不在共享寄件網域清單（`gmail.com`, `googlemail.com`, `yahoo.com`, `outlook.com`, `hotmail.com`, `icloud.com`, `proton.me`, `protonmail.com`, `substack.com`, `sendgrid.net`, `mailchimp.com`, `amazonses.com`, `mailgun.org`, `postmarkapp.com`, `constantcontact.com`）、**且 `records` 中該網域之 `Pass` 紀錄不得使用通用通知前綴（`notice`、`no-reply`、`noreply`、`service`、`eservice`、`info`、`support`、`automail`）**，依 `(-pass_count, from_domain)` 排序。
   - **`spam_rescue_candidates`**：僅納入 `spam_rescue_review is True` 者，輸出 `{message_id, from_addr, from_domain, subject, auth_status, rule_id, matched_context, auto_allowlist: False}`，依 `message_id` 排序。

5. **差量清理計畫建置與 SHA-256 驗章（`compute_plan_hash`, `build_cleanup_plan`, `verify_plan_hash`）**：
   - **Fail-Closed 封口閘門**：`stage != "Finalized"` 或 `scan_complete is not True` → 回傳 `{"status": "STAGED_ONLY", "plan_hash": "", "operation_count": 0, "operations": []}`。
   - 封口完成時，合流確定性 `kind == "Pass"` 與人類決策卡授權之 `approved_ids`（`message_id in approved_ids`），**強制執行零 `BLOCK` 重疊不變量**（凡 `kind == "Block"` 者，即使誤入 `approved_ids` 亦必攔截排除，絕不產出操作）。
   - `channel == "SpamConfirmTrash"` → `add_labels: ["Zhiyi-SpamTrash"], remove_labels: ["SPAM"]`；其餘 → `add_labels: ["Zhiyi-ToDelete"], remove_labels: ["INBOX"]`。操作依 `message_id` 排序去重。
   - `compute_plan_hash(operations)` 與 `verify_plan_hash(plan)` 維持確定性 SHA-256 驗章契約。

6. **實作與簡單度限制**：
   - 純 Python 3.11 標準函式庫（零檔案／網路 I/O）。
   - 每個函式須滿足 Zhiyi Python 簡單度上限：`CC <= 6`、最大巢狀深度 `<= 3`、非空行數 `<= 25`。
