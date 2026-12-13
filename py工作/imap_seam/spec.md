# imap_seam 規格書（v0.1.0）

## 原話與終點
對應 `結構圖.md` 單元 6：`imap_seam`（語言：python｜依賴：無）。
純邏輯零 I/O 模組，收編 IMAP 外殼中的所有協定與郵件解析邏輯（使 `adapters/imap_local_adapter.py` 維持為純薄網路／CLI 外殼），負責：
1. RFC 2047 MIME 標頭解碼（`decode_mime_header`）；
2. IMAP `FETCH` 標頭回應列解析（`parse_imap_meta_line`）；
3. RFC 6154 `SPECIAL-USE` 多語系資料夾名稱偵測（`find_special_use_folder`）；
4. RFC 822 原始郵件純字串轉 `zhiyimail-core` 契約字典（`parse_rfc822_text_to_core`）。

## 範圍與邊界
- **範圍內**：純 Python 標準函式庫零 I/O 字串／MIME／IMAP 回應解析與 core email 正規化。
- **範圍外**：不建立 SSL 連線、不呼叫 `imaplib` 網路指令、不讀寫磁碟或憑證檔。

## 要求
1. **RFC 2047 MIME 標頭解碼（`decode_mime_header`）**：
   - 接收 `raw: str`（若為空字串回傳 `""`），使用 `email.header.decode_header` 逐段解碼，將 `bytes` 以其宣告編碼（若無或無效編碼名則回退 `utf-8`，皆使用 `errors="replace"`）解為字串並串接，最後 `.strip()` 回傳。

2. **IMAP `FETCH` 標頭列解析（`parse_imap_meta_line`）**：
   - 接收單行純文字 `meta_text: str`，回傳字典 `{"uid": str, "thread_id": str, "labels": list[str], "is_starred": bool}`。
   - 以正規表示式抽出 `\bUID\s+(\d+)`、`X-GM-THRID\s+(\d+)`、`FLAGS\s+\(([^)]*)\)` 與 `X-GM-LABELS\s+\(([^)]*)\)`。
   - 將 `X-GM-LABELS` 內的系統標籤映射正規化：`\\Inbox` → `"INBOX"`、`\\Sent` → `"SENT"`、`\\Draft` → `"DRAFT"`、`\\Junk` 或 `\\Spam` → `"SPAM"`、`\\Trash` → `"TRASH"`、`\\Starred` → `"STARRED"`（其餘去引號保留原名）。
   - 若 `FLAGS` 含 `\\Flagged` 或 `labels` 含 `"STARRED"`，則 `is_starred` 為 `True` 且確保 `"STARRED"` 在 `labels` 中（不重複）。

3. **RFC 6154 `SPECIAL-USE` 多語系資料夾偵測（`find_special_use_folder`）**：
   - 接收 `list_lines: list[str]`（IMAP `LIST` 回應各行純文字）、`special_flag: str`（例如 `"\\Junk"`、`"\\Trash"`、`"\\Sent"`）與 `fallback_ascii: list[str]`，回傳匹配之資料夾名稱 `str`（找不到回傳 `""`）。
   - 優先巡覽 `list_lines`，匹配格式 `\(([^)]*)\)\s+"[^"]*"\s+(.+)$`：若 `special_flag.lower()` 出現在括號內旗標字串中（大小寫不敏感），立即回傳去除前後空白的資料夾名稱（保留伺服器原始 Modified UTF-7 字串）。
   - 若 `list_lines` 無命中，回退取 `fallback_ascii` 中第一個純 ASCII（所有字元 `ord < 128` 且非空）名稱（若含空白或 `[` 則加上雙引號）；皆無則回傳 `""`。

4. **RFC 822 原始郵件轉核心輸入契約（`parse_rfc822_text_to_core`）**：
   - 接收 `uid: str`、`thread_id: str`、`labels: list[str]`、`is_starred: bool`、`raw_rfc822: str`、`now_utc_iso: str`、`sent_thread_ids: list[str]` 與 `in_spam: bool`，回傳符合 `zhiyimail-core` 契約的單封信件 `dict`。
   - 以 `email.message_from_string(raw_rfc822)` 解析標頭與 MIME parts：
     - `from_raw` 與 `subject` 經 `decode_mime_header` 解碼。
     - 走訪所有 parts：收集含 `.` 的 `filename`（經 `decode_mime_header`）之小寫前導點副檔名（去重排序）；提取 `text/plain` 與 `text/html` 內文（優先非空 `text/plain`，否則將 `text/html` 移除 `<script>`/`<style>`/`<noscript>` 與標籤並 `html.unescape` 作為回退；絕不在上游靜默截斷）。
     - 解析 `Authentication-Results`（含 `spf=fail`/`dkim=fail`/`dmarc=fail` 判 `"fail"`，否則含 `=pass` 判 `"pass"`，其餘 `"unknown"`）。
     - 解析 `Date` 標頭得 `year` 與 `age_days`（`max(0, (now - dt).days)`；解析失敗回退 `now.year` 與 `0`）。
     - `user_replied = ("SENT" in labels) or (bool(thread_id) and thread_id in sent_thread_ids)`。
     - `unsubscribe_url` 取 `List-Unsubscribe` 中第一個合法 `https://` 或 `mailto:` 目標（無角括號則原樣 `strip()`）。
     - 輸出欄位必含：`message_id`（`f"imap:{uid}"`）、`thread_id`（若空則 `f"imap_t:{uid}"`）、`from_raw`、`subject`、`body_raw`、`labels`（若空則 `["INBOX"]`）、`attachment_exts`、`in_spam`、`is_starred`、`user_replied`、`has_list_unsubscribe`、`is_bulk_auto`、`auth_status`、`age_days`、`parse_error`、`body_extraction_failed`、`year`、`unsubscribe_url`。

## 實作與簡單度限制
- 純 Python 3.11 標準函式庫（零檔案／網路 I/O）。
- 每個函式須滿足 Zhiyi Python 簡單度上限：`CC <= 6`、最大巢狀深度 `<= 3`、非空行數 `<= 25`。
