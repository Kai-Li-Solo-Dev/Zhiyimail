# big_map 規格書（v1.3）

## 原話與終點
對應 `結構圖.md` 單元 5：`big_map`（語言：python｜依賴：無）。
純邏輯零 I/O 模組，作為 Layer 1 輕量全域粗地圖（`MAP_ONLY`，絕不產出清理計畫）與 5 動詞人機介面（`map` / `rescue` / `subs` / `check`）的純計算與報表層，負責：
1. 斷點續掃差集計算（`compute_pending_ids`），確保撞 429 中斷重跑時零重複拉取；
2. 下鑽查詢的網域封口判斷（`is_domain_scope_complete`），防止帶時間裁切的部分下鑽誤放行整域自動封存；
3. 標頭級輕量粗分類與 2 年以上舊信標記（`classify_metadata_row`），僅供畫圖與挑選區塊；
4. 全域粗地圖聚合與 Markdown 渲染（`build_big_map_summary`、`render_big_map_markdown`），強制 `mode="MAP_ONLY"` 與 `can_generate_cleanup_plan=False`；
5. 訂閱清單彙整與報表渲染（`build_subscriptions_summary`、`render_subscriptions_markdown`）；
6. `SPAM`＋`TRASH` 重要信救援與釣魚警示報表渲染（`render_rescue_markdown`）。

## 範圍與邊界
- **範圍內**：純 Python 標準函式庫零 I/O 資料聚合、粗分類、斷點差集、網域封口判定與 Markdown 渲染。
- **範圍外**：不呼叫 Gmail HTTP API、不讀寫磁碟、**絕不產出 `cleanup_plan` 或 `Pass` 清理判定**。

## 要求
1. **斷點續掃差集計算（`compute_pending_ids`）**：
   - 接收 `all_ids: list[str]` 與 `done_ids: list[str]`，回傳尚未掃描的 ID 清單 `list[str]`。
   - 保留 `all_ids` 原本的順序，排除已存在於 `done_ids` 中的 ID，並去重（若 `all_ids` 內有重複 ID 只保留首次出現）。

2. **下鑽查詢網域封口判定（`is_domain_scope_complete`）**：
   - 接收 `query: str` 與 `scan_complete: bool`，回傳 `bool`。
   - Fail-Closed：若 `scan_complete` 不為 `True` 立即回傳 `False`。
   - 檢查 `query.lower()` 是否包含時間或部分裁切關鍵字（`older_than:`、`newer_than:`、`before:`、`after:`）；凡包含任一者即回傳 `False`（禁止只看部分年份就放行整域自動封存），否則回傳 `True`。

3. **標頭級輕量粗分類與舊信標記（`classify_metadata_row`）**：
   - 接收 `norm_msg: dict`（來自 `gmail_seam.normalize_gmail_message` 的標頭級輸出）與 `now_year: int`，回傳精簡列字典 `dict`（含 `message_id`, `thread_id`, `from_addr`, `from_domain`, `subject`, `year`, `is_old_2y`, `has_list_unsubscribe`, `unsubscribe_url`, `rough_bucket`）。
   - 解析 `from_raw` 的純小寫位址與網域（若有 `<...>` 取角括號內，否則取 `strip().lower()`；無 `@` 則網域為 `""`）。
   - `is_old_2y: bool`：當 `int(year) > 0` 且 `now_year - int(year) >= 2` 時為 `True`，否則 `False`。
   - `rough_bucket: str` 依下列確定性優先序分派（僅供畫圖，絕不當作 `Pass` 證據）：
     - (a) `"SPAM"` 在 `labels` → `"SpamFolder"`
     - (b) `from_domain` 結尾為 `.gov`、`.gov.tw` 或包含 `.gov.` → `"FinanceImportant(Gov)"`
     - (c) `"CATEGORY_SOCIAL"` 在 `labels` 或 `from_domain` 屬於 `{"facebookmail.com", "linkedin.com", "twitter.com", "instagram.com", "tumblr.com"}` → `"Social"`
     - (d) `from_domain` 屬於 `{"104.com.tw", "1111.com.tw"}` → `"HR"`
     - (e) `from_domain` 包含任一銀行／券商關鍵片段（`bank`, `cathay`, `fubon`, `esunbank`, `sinopac`, `yuanta`, `bok.com.tw`），但排除 `softbank` → `"FinanceRelated"`
     - (f) `from_domain` 屬於 `{"github.com", "gitlab.com", "pypi.org", "crates.io"}` → `"SystemDevNotice"`
     - (g) `has_list_unsubscribe` 為真或 `"CATEGORY_PROMOTIONS"` 在 `labels`：若主旨（不區分大小寫）含促銷字（`優惠`, `折扣`, `特賣`, `sale`, `% off`, `promo`, `deal`）→ `"PromoNewsletter"`，否則 `"ContentNewsletter"`
     - (h) 其餘 → `"HumanOrOther"`

4. **全域粗地圖聚合與 Markdown 渲染（`build_big_map_summary`, `render_big_map_markdown`）**：
   - `build_big_map_summary(rows: list[dict], target_total: int, top_n: int) -> dict`：
     - 強制輸出 `"mode": "MAP_ONLY"` 與 `"can_generate_cleanup_plan": False`。
     - 計算 `scanned_total = len(rows)`、`target_total = int(target_total)`、`complete = (len(rows) >= int(target_total))`、`bucket_counts`（各 `rough_bucket` 封數 dict）、`year_counts`（依年份字串排序之封數 dict）。
     - 依 `from_domain`（空字串記為 `"(unknown)"`）分組取封數最多的前 `top_n` 個網域（同封數依網域字典序），每筆含：`domain`, `count`, `share_pct`（四捨五入至小數第 1 位）, `old_2y_count`, `rough_bucket`（該域最多封數之分類）, `year_span`（如 `"2024"` 或 `"2021-2024"`，無有效年份則 `""`）, `dual_purpose_sender`（該域任一寄件人 `@` 前 local-part 屬於通用通知前綴 `notice`/`no-reply`/`noreply`/`service`/`eservice`/`info`/`support`/`automail`）, `drill_down_query`（`f"from:{domain}"`）, `old_drill_down_query`（`f"from:{domain} older_than:2y"`）。
   - `render_big_map_markdown(big_map: dict) -> str`：
     - 輸出精簡 Markdown 字串，必含標題（含 `MAP_ONLY`）、進度統計、大分類鳥瞰表、Top 寄件網域熱區表（含 2 年以上舊信封數、共用前綴警示 `⚠️` 與 `zhiyimail check` 指令）、以及年份熱區。

5. **訂閱清單彙整與報表渲染（`build_subscriptions_summary`, `render_subscriptions_markdown`）**：
   - `build_subscriptions_summary(rows: list[dict]) -> list[dict]`：
     - 僅納入 `has_list_unsubscribe` 為真的列，**依 `from_addr.lower()` 分組**（同寄件人每封信即使帶不同單次 token 的退訂連結亦合併計數，保留最後一筆非空 `unsubscribe_url`），依 `(-count, from_addr)` 排序。
     - 每筆輸出：`from_addr`, `from_domain`, `count`, `dual_purpose_warning`（local-part 屬通用通知前綴則 `True`）, `unsubscribe_url`, `requires_check_before_auto_archive`（固定為 `True`，提醒必須先跑 `check` 才能設定整域自動封存）。
   - `render_subscriptions_markdown(subs: list[dict]) -> str`：
     - 輸出 `SUBS.md` Markdown 表格，明確標示「整域封存前須先對該網域執行 `zhiyimail check`」與共用前綴警示 `⚠️`。

6. **垃圾信與垃圾桶救援報表渲染（`render_rescue_markdown`）**：
   - `render_rescue_markdown(records: list[dict], origin_folders: dict) -> str`：
     - `records` 為 Rust 核心針對 `SPAM`／`TRASH` 輸出的判決紀錄；`origin_folders` 為 `{message_id: "SPAM" | "TRASH"}` 對照表（缺鍵預設 `"SPAM"`）。
     - 依 `message_id` 排序分別列出三區統計與明細：
       1. 建議檢查救回（`spam_rescue_review is True`）：顯示 `[SPAM]` 或 `[TRASH]` 來源標籤、`from_addr`、`subject` 與 `rule_id`，並標註絕不自動加白名單；
       2. `⚠️ 疑似假冒釣魚`（`phishing_suspect is True`）：顯示來源標籤、`from_addr`、`subject` 與 `auth=fail` 警示；
       3. 確認普通垃圾封數（`channel == "SpamConfirmTrash"`）。

## 實作與簡單度限制
- 純 Python 3.11 標準函式庫（零檔案／網路 I/O）。
- 每個函式須滿足 Zhiyi Python 簡單度上限：`CC <= 6`、最大巢狀深度 `<= 3`、非空行數 `<= 25`。
