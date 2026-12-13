# imap_protocol 規格書（v0.1.1）

## 原話與終點
對應 `結構圖.md` 單元 7：`imap_protocol`（語言：python｜依賴：無）。
純邏輯零 I/O 模組，負責 IMAP 連線協定分流、跨資料夾可逆還原錨點編解碼，以及標準 IMAP 搜尋語法轉譯（使 `zhiyimail/adapters/imap_local_adapter.py` 不再靠主機名稱猜測能力、不再跨資料夾誤用舊 `INBOX` UID、也不再於非 Gmail 伺服器靜默將查詢退回 `ALL`）。

## 範圍與邊界
- **範圍內**：純 Python 3.11 標準函式庫零 I/O 字串解析、日期推算、IMAP `SEARCH` wire-ready token 轉譯與 WAL 還原錨點編解碼。
- **範圍外**：不建立 SSL 連線、不呼叫 `imaplib` 指令、不讀寫磁碟或環境變數。

## 要求
1. **IMAP 能力偵測（`detect_imap_capabilities`）**：
   - 接收 `cap_text: str`（伺服器 `CAPABILITY` 回應純文字，可為空字串或大小寫混合），回傳 `{"has_gm_ext": bool, "has_uidplus": bool, "provider_mode": str}`。
   - 以空白切分 token 後轉大寫集合比對：包含 `"X-GM-EXT-1"` 則 `has_gm_ext=True`；包含 `"UIDPLUS"` 則 `has_uidplus=True`。
   - `provider_mode` 判定順序：若 `has_gm_ext` 為真回傳 `"gmail_ext"`；否則若 `has_uidplus` 為真回傳 `"standard_uidplus"`；其餘回傳 `"standard_basic"`。

2. **Gmail 跨資料夾唯一 ID 萃取（`extract_gm_msgid`）**：
   - 接收 `meta_text: str`（IMAP `FETCH` 回應列純文字），以不分大小寫正規表示式 `\bX-GM-MSGID\s+(\d+)\b` 抽取 64-bit 數字字串；未命中回傳 `""`。

3. **RFC 4315 `COPYUID` 回應解析（`parse_copyuid_response`）**：
   - 接收 `resp_texts: list[str]`（IMAP `COPY` 指令回傳之回應字串清單），回傳 `{"ok": bool, "uidvalidity": str, "src_uid": str, "dst_uid": str}`。
   - 巡覽清單搜尋不分大小寫 `\[COPYUID\s+(\d+)\s+(\d+)\s+(\d+)\]`（僅支援單封信精準一對一 UID；含逗號或冒號之區間不視為單封命中）。
   - 命中第一筆即回傳 `{"ok": True, "uidvalidity": g1, "src_uid": g2, "dst_uid": g3}`；皆未命中回傳 `{"ok": False, "uidvalidity": "", "src_uid": "", "dst_uid": ""}`。

4. **IMAP 搜尋查詢轉譯（`translate_imap_search`）**：
   - 接收 `query: str`、`provider_mode: str`、`today_iso: str`（格式 `YYYY-MM-DD`，用於計算 `older_than` / `newer_than` 相對日期），回傳 `{"ok": bool, "mode": str, "tokens": list[str], "error": str}`。
   - **統一 wire-ready 契約**：所有含字串值的搜尋參數（`gmail_ext` 的 `X-GM-RAW` 與標準 IMAP 的 `FROM`、`SUBJECT`）皆統一由本單元轉義 `\` → `\\`、`"` → `\"` 並包上雙引號（`f'"{escaped}"'`），讓外殼可直接傳給 IMAP `UID SEARCH` 不必二次加框。
   - 去除前後空白後，若 `query` 為空或小寫為 `"all"` 或 `"in:inbox"`，任何 `provider_mode` 皆回傳 `{"ok": True, "mode": "all", "tokens": ["ALL"], "error": ""}`。
   - 若 `provider_mode == "gmail_ext"`：回傳 `{"ok": True, "mode": "gm_raw", "tokens": ["X-GM-RAW", wire_quoted(query)], "error": ""}`。
   - 若 `provider_mode` 非 `"gmail_ext"`（標準 IMAP）：以空白切分條件（支援雙引號包住含空白的值，例如 `subject:"Security alert"`；若有未閉合雙引號則回傳 `ok=False`），逐條轉譯：
     - `from:<val>`（`<val>` 非空）→ `["FROM", wire_quoted(val)]`
     - `subject:<val>`（`<val>` 非空）→ `["SUBJECT", wire_quoted(val)]`
     - `older_than:<N>d` 或 `older_than:<N>y`（`<N>` 為正整數，`y` 以 `N * 365` 天計，自 `today_iso` 往前推算；若日期下溢或溢位觸發 `ValueError`/`OverflowError` 須 Fail-Closed 回傳 `ok=False`）→ `["BEFORE", DD-Mon-YYYY]`（英文三字月名如 `Jan`..`Dec`，不受系統 locale 影響）
     - `newer_than:<N>d` 或 `newer_than:<N>y`（同上）→ `["SINCE", DD-Mon-YYYY]`
     - 若 `today_iso` 無法解析為合法 `YYYY-MM-DD` 日期且查詢用到相對日期，或任一條件不在上述 4 種白名單內（如 `has:attachment`、`OR`、`label:foo`、空值、非正整數），一律回傳 `{"ok": False, "mode": "error", "tokens": [], "error": "unsupported_standard_imap_query:<原因>"}`，**嚴禁靜默退回 `ALL`**。

5. **IMAP 寫入前置守門（`plan_imap_apply_guard`）**：
   - 接收 `provider_mode: str`，回傳 `{"allowed": bool, "reason": str}`。
   - 僅 `"gmail_ext"` 與 `"standard_uidplus"` 回傳 `{"allowed": True, "reason": ""}`；其餘一律回傳 `{"allowed": False, "reason": "server_lacks_uidplus_or_gm_ext"}`。

6. **WAL 跨資料夾還原錨點編碼（`build_imap_wal_ref`）**：
   - 接收 `provider_mode: str`、`inbox_uid: str`、`gm_msgid: str`、`copyuid: dict`，回傳錨點字串 `str`（資料不齊全、型別不符或 UID 校驗不符時回傳 `""`）。
   - 若 `provider_mode == "gmail_ext"`：須 `gm_msgid` 為純數字非空字串，回傳 `f"gm:{gm_msgid}"`；否則回傳 `""`。
   - 若 `provider_mode == "standard_uidplus"`：須 `copyuid` 為字典且 `copyuid.get("ok") is True`（嚴格布林），`inbox_uid`、`uidvalidity`、`src_uid`、`dst_uid` 皆為純數字非空字串，**且 `copyuid.get("src_uid") == inbox_uid`**（防止伺服器回應錯位寫入錯誤 UID），全部通過回傳 `f"uidplus:{uidvalidity}:{dst_uid}"`；否則回傳 `""`。
   - 其餘 `provider_mode` 一律回傳 `""`。

7. **WAL 跨資料夾還原錨點解碼（`parse_imap_wal_ref`）**：
   - 接收 `ref_str: str`，回傳 `{"kind": str, "gm_msgid": str, "uidvalidity": str, "dst_uid": str}`。
   - 若符合 `^gm:(\d+)$`：回傳 `{"kind": "gmail_msgid", "gm_msgid": g1, "uidvalidity": "", "dst_uid": ""}`。
   - 若符合 `^uidplus:(\d+):(\d+)$`：回傳 `{"kind": "uidplus", "gm_msgid": "", "uidvalidity": g1, "dst_uid": g2}`。
   - 其餘一律回傳 `{"kind": "invalid", "gm_msgid": "", "uidvalidity": "", "dst_uid": ""}`。

## 實作與簡單度限制
- 純 Python 3.11 標準函式庫（零檔案／網路 I/O）。
- 每個函式須滿足 Zhiyi Python 簡單度上限：`CC <= 6`、最大巢狀深度 `<= 3`、非空行數 `<= 25`。
