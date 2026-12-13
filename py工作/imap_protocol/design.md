# imap_protocol 設計書

## 共用匯入
`import.txt` 已含 `from datetime import date, timedelta` 與 `import re`。

---

### detect_imap_capabilities
- 拿到：cap_text: str
- 交出：dict（keys: has_gm_ext, has_uidplus, provider_mode）
- 要做的事：`tokens = set(cap_text.upper().split())`；`has_gm_ext = "X-GM-EXT-1" in tokens`；`has_uidplus = "UIDPLUS" in tokens`；若 `has_gm_ext` 為真則 `provider_mode = "gmail_ext"`，否則若 `has_uidplus` 為真則 `provider_mode = "standard_uidplus"`，否則 `provider_mode = "standard_basic"`；回傳 `{"has_gm_ext": has_gm_ext, "has_uidplus": has_uidplus, "provider_mode": provider_mode}`。
- 例子：detect_imap_capabilities("IMAP4rev1 X-GM-EXT-1 UIDPLUS") -> {"has_gm_ext": True, "has_uidplus": True, "provider_mode": "gmail_ext"}；detect_imap_capabilities("IMAP4rev1 UIDPLUS") -> {"has_gm_ext": False, "has_uidplus": True, "provider_mode": "standard_uidplus"}；detect_imap_capabilities("") -> {"has_gm_ext": False, "has_uidplus": False, "provider_mode": "standard_basic"}

### extract_gm_msgid
- 拿到：meta_text: str
- 交出：str
- 要做的事：用 `m = re.search(r"\bX-GM-MSGID\s+(\d+)\b", meta_text, flags=re.IGNORECASE)` 搜尋；若 `m is not None` 回傳 `m.group(1)`，否則回傳 `""`。
- 例子：extract_gm_msgid("1 (UID 123 X-GM-MSGID 1278455344230334865)") -> "1278455344230334865"；extract_gm_msgid("1 (UID 123)") -> ""

### parse_copyuid_response
- 拿到：resp_texts: list[str]
- 交出：dict（keys: ok, uidvalidity, src_uid, dst_uid）
- 要做的事：逐一走訪 `resp_texts` 得 `text`：用 `m = re.search(r"\[COPYUID\s+(\d+)\s+(\d+)\s+(\d+)\]", text, flags=re.IGNORECASE)` 搜尋；若 `m is not None` 立即回傳 `{"ok": True, "uidvalidity": m.group(1), "src_uid": m.group(2), "dst_uid": m.group(3)}`；迴圈結束仍無命中則回傳 `{"ok": False, "uidvalidity": "", "src_uid": "", "dst_uid": ""}`。
- 例子：parse_copyuid_response(["[COPYUID 123 45 678] COPY completed"]) -> {"ok": True, "uidvalidity": "123", "src_uid": "45", "dst_uid": "678"}；parse_copyuid_response(["[COPYUID 123 45:46 678:679]"]) -> {"ok": False, "uidvalidity": "", "src_uid": "", "dst_uid": ""}；parse_copyuid_response([]) -> {"ok": False, "uidvalidity": "", "src_uid": "", "dst_uid": ""}

### _split_query_terms
- 拿到：query: str
- 交出：list [ok: bool, terms: list[str]]
- 要做的事：若 `query.count('"') % 2 != 0` 回傳 `[False, []]`；用 `raw_terms = re.findall(r'(?:[^\s"]+|"[^"]*")+', query)` 切出各條件（保留雙引號內空白）；將每個元素移除雙引號得 `terms = [t.replace('"', "") for t in raw_terms]`；回傳 `[True, terms]`。
- 例子：_split_query_terms('from:a@b.com subject:"Security alert"') -> [True, ["from:a@b.com", "subject:Security alert"]]；_split_query_terms('subject:"unclosed') -> [False, []]

### _parse_relative_days
- 拿到：amount_str: str
- 交出：int
- 要做的事：用 `m = re.fullmatch(r"(\d+)([dDyY])", amount_str)` 比對；若 `m is None` 回傳 `0`；`amount = int(m.group(1))`；若 `amount <= 0` 回傳 `0`；若 `m.group(2).lower() == "y"` 回傳 `amount * 365`，否則回傳 `amount`。
- 例子：_parse_relative_days("30d") -> 30；_parse_relative_days("2y") -> 730；_parse_relative_days("0d") -> 0

### _compute_imap_date
- 拿到：today_iso: str, amount_str: str
- 交出：str
- 要做的事：定義固定英文三字月名表 `months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")`；`days = _parse_relative_days(amount_str)`；若 `not all([days > 0, bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", today_iso))])` 回傳 `""`；在 `try` 區塊內執行 `target = date.fromisoformat(today_iso) - timedelta(days=days)`，若拋出 `(ValueError, OverflowError)` 回傳 `""`；回傳 `f"{target.day:02d}-{months[target.month - 1]}-{target.year:04d}"`。
- 例子：_compute_imap_date("2026-12-14", "30d") -> "14-Nov-2026"；_compute_imap_date("2026-12-14", "2y") -> "14-Dec-2024"；_compute_imap_date("2026-12-14", "3000y") -> ""；_compute_imap_date("bad-date", "30d") -> ""

### _translate_one_term
- 拿到：term: str, today_iso: str
- 交出：list [ok: bool, tokens: list[str], error: str]
- 要做的事：定義 `text_ops = {"from": "FROM", "subject": "SUBJECT"}` 與 `date_ops = {"older_than": "BEFORE", "newer_than": "SINCE"}`；`key, sep, val = term.partition(":")`；`key_low, val_clean = key.lower(), val.strip()`；若 `not all([sep, val_clean])` 回傳 `[False, [], f"unsupported_standard_imap_query:{term}"]`；若 `key_low in text_ops`：做 wire-ready 轉義 `escaped = val_clean.replace("\\", "\\\\").replace('"', '\\"')`，回傳 `[True, [text_ops[key_low], f'"{escaped}"'], ""]`；若 `key_low in date_ops`：呼叫 `imap_date = _compute_imap_date(today_iso, val_clean)`，若 `imap_date` 非空回傳 `[True, [date_ops[key_low], imap_date], ""]`；其餘回傳 `[False, [], f"unsupported_standard_imap_query:{term}"]`。
- 例子：_translate_one_term("from:news@a.com", "2026-12-14") -> [True, ["FROM", '"news@a.com"'], ""]；_translate_one_term("subject:Security alert", "2026-12-14") -> [True, ["SUBJECT", '"Security alert"'], ""]；_translate_one_term("older_than:30d", "2026-12-14") -> [True, ["BEFORE", "14-Nov-2026"], ""]；_translate_one_term("has:attachment", "2026-12-14") -> [False, [], "unsupported_standard_imap_query:has:attachment"]

### _translate_standard_terms
- 拿到：cleaned: str, today_iso: str
- 交出：dict（keys: ok, mode, tokens, error）
- 要做的事：呼叫 `split_ok, terms = _split_query_terms(cleaned)`；若 `not split_ok` 回傳 `{"ok": False, "mode": "error", "tokens": [], "error": "unsupported_standard_imap_query:unclosed_quote"}`；`tokens = []`；逐一走訪 `terms` 得 `term`：呼叫 `ok, part, err = _translate_one_term(term, today_iso)`，若 `not ok` 回傳 `{"ok": False, "mode": "error", "tokens": [], "error": err}`，否則 `tokens.extend(part)`；迴圈結束回傳 `{"ok": True, "mode": "standard", "tokens": tokens, "error": ""}`。
- 例子：_translate_standard_terms('from:news@a.com older_than:30d', "2026-12-14") -> {"ok": True, "mode": "standard", "tokens": ["FROM", '"news@a.com"', "BEFORE", "14-Nov-2026"], "error": ""}；_translate_standard_terms('subject:"unclosed', "2026-12-14") -> {"ok": False, "mode": "error", "tokens": [], "error": "unsupported_standard_imap_query:unclosed_quote"}

### translate_imap_search
- 拿到：query: str, provider_mode: str, today_iso: str
- 交出：dict（keys: ok, mode, tokens, error）
- 要做的事：`cleaned = query.strip()`；若 `cleaned.lower() in ("", "all", "in:inbox")` 回傳 `{"ok": True, "mode": "all", "tokens": ["ALL"], "error": ""}`；若 `provider_mode == "gmail_ext"`：`escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')`，回傳 `{"ok": True, "mode": "gm_raw", "tokens": ["X-GM-RAW", f'"{escaped}"'], "error": ""}`；否則呼叫並回傳 `_translate_standard_terms(cleaned, today_iso)`（`FROM`、`SUBJECT` 值亦統一做 wire-ready 轉義並加雙引號）。
- 例子：translate_imap_search("", "standard_uidplus", "2026-12-14") -> {"ok": True, "mode": "all", "tokens": ["ALL"], "error": ""}；translate_imap_search('subject:"a\\b"', "gmail_ext", "2026-12-14") -> {"ok": True, "mode": "gm_raw", "tokens": ["X-GM-RAW", '"subject:\\"a\\\\b\\""'], "error": ""}；translate_imap_search('subject:"Security alert"', "standard_uidplus", "2026-12-14") -> {"ok": True, "mode": "standard", "tokens": ["SUBJECT", '"Security alert"'], "error": ""}；translate_imap_search("has:attachment", "standard_uidplus", "2026-12-14") -> {"ok": False, "mode": "error", "tokens": [], "error": "unsupported_standard_imap_query:has:attachment"}

### plan_imap_apply_guard
- 拿到：provider_mode: str
- 交出：dict（keys: allowed, reason）
- 要做的事：若 `provider_mode in ("gmail_ext", "standard_uidplus")` 回傳 `{"allowed": True, "reason": ""}`；否則回傳 `{"allowed": False, "reason": "server_lacks_uidplus_or_gm_ext"}`。
- 例子：plan_imap_apply_guard("gmail_ext") -> {"allowed": True, "reason": ""}；plan_imap_apply_guard("standard_basic") -> {"allowed": False, "reason": "server_lacks_uidplus_or_gm_ext"}

### build_imap_wal_ref
- 拿到：provider_mode: str, inbox_uid: str, gm_msgid: str, copyuid: dict
- 交出：str
- 要做的事：若 `all([provider_mode == "gmail_ext", isinstance(gm_msgid, str), bool(re.fullmatch(r"[0-9]+", str(gm_msgid)))])` 回傳 `f"gm:{gm_msgid}"`；若 `provider_mode != "standard_uidplus"` 回傳 `""`；`data = copyuid if isinstance(copyuid, dict) else {}`；`uv, src, dst = data.get("uidvalidity", ""), data.get("src_uid", ""), data.get("dst_uid", "")`；檢查 `types_ok = all([data.get("ok") is True, isinstance(inbox_uid, str), isinstance(uv, str), isinstance(src, str), isinstance(dst, str)])` 與 `digits_ok = all([bool(re.fullmatch(r"[0-9]+", str(inbox_uid))), bool(re.fullmatch(r"[0-9]+", str(uv))), bool(re.fullmatch(r"[0-9]+", str(src))), bool(re.fullmatch(r"[0-9]+", str(dst)))])`；若 `all([types_ok, digits_ok, src == inbox_uid])` 回傳 `f"uidplus:{uv}:{dst}"`，否則回傳 `""`。
- 例子：build_imap_wal_ref("gmail_ext", "101", "1278455344230334865", {}) -> "gm:1278455344230334865"；build_imap_wal_ref("standard_uidplus", "101", "", {"ok": True, "uidvalidity": "99", "src_uid": "101", "dst_uid": "505"}) -> "uidplus:99:505"；build_imap_wal_ref("standard_uidplus", "101", "", {"ok": True, "uidvalidity": "99", "src_uid": "999", "dst_uid": "505"}) -> ""；build_imap_wal_ref("standard_basic", "101", "123", {}) -> ""

### parse_imap_wal_ref
- 拿到：ref_str: str
- 交出：dict（keys: kind, gm_msgid, uidvalidity, dst_uid）
- 要做的事：用 `m_gm = re.fullmatch(r"gm:([0-9]+)", ref_str)` 比對，若命中回傳 `{"kind": "gmail_msgid", "gm_msgid": m_gm.group(1), "uidvalidity": "", "dst_uid": ""}`；用 `m_up = re.fullmatch(r"uidplus:([0-9]+):([0-9]+)", ref_str)` 比對，若命中回傳 `{"kind": "uidplus", "gm_msgid": "", "uidvalidity": m_up.group(1), "dst_uid": m_up.group(2)}`；否則回傳 `{"kind": "invalid", "gm_msgid": "", "uidvalidity": "", "dst_uid": ""}`。
- 例子：parse_imap_wal_ref("gm:1278455344230334865") -> {"kind": "gmail_msgid", "gm_msgid": "1278455344230334865", "uidvalidity": "", "dst_uid": ""}；parse_imap_wal_ref("uidplus:99:505") -> {"kind": "uidplus", "gm_msgid": "", "uidvalidity": "99", "dst_uid": "505"}；parse_imap_wal_ref("101") -> {"kind": "invalid", "gm_msgid": "", "uidvalidity": "", "dst_uid": ""}

## Requirement Coverage
- 1: detect_imap_capabilities
- 2: extract_gm_msgid
- 3: parse_copyuid_response
- 4: translate_imap_search, _translate_standard_terms, _split_query_terms, _translate_one_term, _compute_imap_date, _parse_relative_days
- 5: plan_imap_apply_guard
- 6: build_imap_wal_ref
- 7: parse_imap_wal_ref
