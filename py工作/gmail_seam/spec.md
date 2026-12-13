# gmail_seam 規格書（v1.2）

## 原話與終點
對應 `結構圖.md` 單元 4：`gmail_seam`（語言：python｜依賴：無）。
純邏輯零 I/O 模組，作為 Gmail API 轉接層與 Rust 核心之間的唯一受管接縫契約，以及全產品唯一權威的 Write-Ahead Log（JSONL）狀態機，負責：
1. MIME 內文抽取、純 HTML 可見文字回退（Fallback）與誠實解碼失敗／不靜默截斷契約；
2. Gmail 訊息資源正規化為 `zhiyimail-core` 輸入格式，包含 `sent_thread_ids` 跨討論串回覆錨點與多目標 `List-Unsubscribe` 挑選；
3. 從 `cleanup_plan.operations` 動態收集所有非 Gmail 系統標籤供外殼統一解析 Label ID；
4. 全產品唯一權威的逐筆 JSONL Write-Ahead Log 紀錄建構（`PENDING` / `APPLIED` / `FAILED` / `ROLLED_BACK`）與中斷後逆序冪等還原清單計算。

## 範圍與邊界
- **範圍內**：純 Python 標準函式庫零 I/O 資料轉換、HTML 可見文字提取、多目標退訂標頭挑選、自訂標籤收集與 JSONL WAL 狀態機／逆序還原計算。
- **範圍外**：不執行 OAuth 認證、不呼叫 Gmail HTTP API、不讀寫磁碟檔案（磁碟 `append` / `fsync` 與 HTTP 呼叫由單元 5 `mail_shell` 轄下薄外殼執行）。

## 要求
1. **HTML 轉可見純文字（`html_to_plain_text`）**：
   - 接收 `html_text: str`，回傳清理後的可見純文字 `str`。
   - 必須移除 `<script>...</script>`、`<style>...</style>`、`<noscript>...</noscript>` 區塊（大小寫不敏感、跨行匹配）及其內部內容，避免腳本／樣式干擾關鍵字掃描。
   - 將常見區塊與換行標籤（`br`, `p`, `div`, `li`, `tr`, `h1`-`h6`）轉為換行，移除其餘 HTML 標籤，並還原 HTML 實體（`html.unescape`）；空白或空字串回傳 `""`。

2. **MIME 內文與附件副檔名抽取（`extract_body_and_attachments`）**：
   - 接收 Gmail API 的 `payload: dict`，回傳 `(body_text: str, attachment_exts: list[str], body_extraction_failed: bool)`。
   - 遞迴走訪 `payload` 與巢狀 `parts`：
     - 收集所有含 `.` 的 `filename` 副檔名，正規化為含前導 `.` 的小寫字串（如 `".pdf"`），去重並排序。
     - 以 URL-safe Base64（自動補齊省略的 `=` padding）與 UTF-8（`errors="replace"`）解碼 `text/plain` 與 `text/html` 的 `body.data`；若任一 part 解碼發生例外，將 `body_extraction_failed` 設為 `True`。
   - **回退策略**：若存在非空 `text/plain` 內容則以 `"\n"` 串接回傳；若無非空 `text/plain` 但存在 `text/html` 則將 HTML 經 `html_to_plain_text` 轉換後串接回傳；皆無則回傳 `""`。
   - **禁止上游靜默截斷**：絕不在本函式截斷長內文，確保超過 64 KB 的長信完整送交 Rust 核心 Gate 1 誠實觸發 `body_truncated`。

3. **多目標 `List-Unsubscribe` 挑選（`pick_unsubscribe_url`）**：
   - 接收原始 `list_unsubscribe_raw: str`，回傳單一 `str`。
   - 若標頭含逗號分隔的多個 `<...>` 候選（例如 `<http://insecure.example>, <https://safe.example/unsub>`），優先回傳第一個合法安全目標（以 `https://` 開頭且主機名含 `.` 且無空白／控制字元，或以 `mailto:` 開頭且含單一 `@` 且網域含 `.` 且無空白／控制字元）。
   - 若無安全候選但存在 `<...>` 項目，回傳第一個去角括號字串；若無角括號則回傳 `strip()` 後原字串。

4. **Gmail 訊息資源正規化（`normalize_gmail_message`）**：
   - 接收 `msg: dict`、`now_utc_iso: str`（ISO-8601 UTC 時間字串，如 `"2026-12-13T00:00:00Z"`）與 `sent_thread_ids: list[str]`（使用者曾寄出回覆的 `thread_id` 清單），回傳符合 `zhiyimail-core` 契約的單封信件 `dict`。
   - **回覆錨點（Seam 2）**：`user_replied = ("SENT" in labels) or (bool(thread_id) and thread_id in sent_thread_set)`，確保 `in:inbox` 查詢下已回覆討論串仍受 Gate 2 `hard.user_replied` 保護。
   - 若 `extract_body_and_attachments` 回傳空字串且 `body_extraction_failed` 為 `False`，才回退使用 `msg.get("snippet", "")`；若 `body_extraction_failed` 為 `True`，必須原樣傳遞 `body_extraction_failed: True`。
   - 解析 `Authentication-Results` 為 `"fail"` / `"pass"` / `"unknown"`（含 `spf=fail`/`dkim=fail`/`dmarc=fail` 優先判 `"fail"`；否則含任一 `=pass` 判 `"pass"`；其餘 `"unknown"`）。
   - 解析信件年份與信齡 `age_days`（優先 `internalDate` 毫秒時間戳，次之 `Date` 標頭；解析失敗回退 `now_utc.year` 與 `0`；`age_days` 不小於 `0`）。
   - 輸出欄位須完整包含：`message_id`, `thread_id`, `from_raw`, `subject`, `body_raw`, `labels`, `attachment_exts`, `in_spam`, `is_starred`, `user_replied`, `has_list_unsubscribe`, `is_bulk_auto`, `auth_status`, `age_days`, `parse_error`, `body_extraction_failed`, `year`, `unsubscribe_url`。

5. **動態全自訂標籤收集（`collect_custom_label_names`）**：
   - 接收 `operations: list[dict]`，回傳排序後不重複的字串清單 `list[str]`。
   - 掃描每筆操作的 `add_labels` 與 `remove_labels`，排除 Gmail 內建系統標籤（`INBOX`, `SPAM`, `TRASH`, `UNREAD`, `STARRED`, `IMPORTANT`, `SENT`, `DRAFT`, `CATEGORY_PERSONAL`, `CATEGORY_SOCIAL`, `CATEGORY_PROMOTIONS`, `CATEGORY_UPDATES`, `CATEGORY_FORUMS`），回傳所有需要解析或建立的自訂標籤名（例如 `Zhiyi-ToDelete`、`Zhiyi-SpamTrash`）。

6. **唯一權威 JSONL WAL 紀錄建構與逆序冪等還原計算（`make_wal_record`, `compute_rollback_actions`）**：
   - `make_wal_record(plan_hash: str, message_id: str, added: list[str], removed: list[str], status: str, error: str = "") -> dict`：
     - `status` 僅允許 `"PENDING"`、`"APPLIED"`、`"FAILED"`、`"ROLLED_BACK"`（不合法須拋出 `ValueError`）。
     - 回傳標準 JSON-serializable 字典（含 `plan_hash`, `message_id`, `added`, `removed`, `status`，若有 `error` 則附帶 `error`）。
   - `compute_rollback_actions(wal_lines: list[str]) -> list[dict]`：
     - 接收 JSONL WAL 逐行字串清單，忽略空白行，解析每行 JSON 物件。
     - 針對每個 `message_id`，依最新狀態判斷是否需還原：
       - 若最新狀態為 `"APPLIED"`，或為 `"PENDING"` 且該 `message_id` 後續未記錄 `"FAILED"` 與 `"ROLLED_BACK"`，則納入待還原清單（涵蓋「已套用」與「送出後斷線未確認」兩種中斷情形，因差量操作具冪等性）。
       - 若該 `message_id` 最新狀態為 `"FAILED"` 或 `"ROLLED_BACK"`，則不需還原。
     - 依 WAL 出現的**逆序**輸出待還原操作清單，每筆格式為 `{"message_id": str, "add_labels": list[str], "remove_labels": list[str]}`，其中 `add_labels` 為原紀錄的 `removed`、`remove_labels` 為原紀錄的 `added`（差量逆轉）。

## 實作與簡單度限制
- 純 Python 3.11 標準函式庫（零檔案／網路 I/O）。
- 每個函式須滿足 Zhiyi Python 簡單度上限：`CC <= 6`、最大巢狀深度 `<= 3`、非空行數 `<= 25`。
