# imap_seam 設計書

## 共用匯入
`import.txt` 已含 `email`, `email.header`, `email.utils`, `html`, `re`, `datetime`, `timezone`。

---

### decode_mime_header
- 拿到：raw: str
- 交出：str
- 要做的事：若 raw 為空字串回傳 ""；呼叫 email.header.decode_header(raw) 得 parts；逐一走訪 (data, charset)：若 data 為 bytes 則 enc = charset 或 "utf-8"，try data.decode(enc, errors="replace")，except LookupError 改 data.decode("utf-8", errors="replace")；否則 s = data；收集所有 s 後 "".join 並 .strip() 回傳。
- 例子：decode_mime_header("=?utf-8?B?5L2g5aW9?=") -> "你好"；decode_mime_header("") -> ""；decode_mime_header("Hello") -> "Hello"

### _split_imap_tokens
- 拿到：s: str
- 交出：list[str]
- 要做的事：tokens = []；用 re.finditer(r'"([^"]*)"|(\S+)', s) 逐一走訪 m；若 m.group(1) 非 None 則 append m.group(1)，否則 append m.group(2)；回傳 tokens。
- 例子：_split_imap_tokens('"\\Inbox" "\\Sent" "Work"') -> ["\\Inbox", "\\Sent", "Work"]；_split_imap_tokens("") -> []

### _normalize_label
- 拿到：raw: str
- 交出：str
- 要做的事：定義 mapping = {"\\Inbox": "INBOX", "\\Sent": "SENT", "\\Draft": "DRAFT", "\\Junk": "SPAM", "\\Spam": "SPAM", "\\Trash": "TRASH", "\\Starred": "STARRED"}；若 raw in mapping 回傳 mapping[raw]；否則回傳 raw.strip('"')。
- 例子：_normalize_label("\\Inbox") -> "INBOX"；_normalize_label("\\Junk") -> "SPAM"；_normalize_label("Work") -> "Work"

### parse_imap_meta_line
- 拿到：meta_text: str
- 交出：dict（keys: uid, thread_id, labels, is_starred）
- 要做的事：用 `(re.findall(r'\bUID\s+(\d+)', meta_text) + [""])[0]` 取 `uid`、`(re.findall(r'X-GM-THRID\s+(\d+)', meta_text) + [""])[0]` 取 `thread_id`、`(re.findall(r'FLAGS\s+\(([^)]*)\)', meta_text) + [""])[0]` 取 `flags_str`、`(re.findall(r'X-GM-LABELS\s+\(([^)]*)\)', meta_text) + [""])[0]` 取 `labels_str`；`labels = list(map(_normalize_label, _split_imap_tokens(labels_str)))`；`is_starred = any(["\\Flagged" in flags_str, "STARRED" in labels])`；若 `all([is_starred, "STARRED" not in labels])` 則 `labels.append("STARRED")`；回傳 `{"uid": uid, "thread_id": thread_id, "labels": labels, "is_starred": is_starred}`。
- 例子：parse_imap_meta_line('1 (UID 123 X-GM-THRID 456 FLAGS (\\Seen \\Flagged) X-GM-LABELS ("\\Inbox" "\\Sent" "Work"))') -> {"uid": "123", "thread_id": "456", "labels": ["INBOX", "SENT", "Work", "STARRED"], "is_starred": True}；parse_imap_meta_line("") -> {"uid": "", "thread_id": "", "labels": [], "is_starred": False}

### find_special_use_folder
- 拿到：list_lines: list[str], special_flag: str, fallback_ascii: list[str]
- 交出：str
- 要做的事：`target = special_flag.lower()`；逐一走訪 `list_lines`：`m = re.match(r'\(([^)]*)\)\s+"[^"]*"\s+(.+)$', line)`，若 `m is not None` 且 `target in m.group(1).lower()` 則回傳 `m.group(2).strip()`；若無命中，用 `valid = list(filter(lambda n: all([bool(n), n.isascii()]), fallback_ascii))` 過濾純 ASCII 非空名稱，若 `not valid` 回傳 `""`，否則取 `name = valid[0]`，回傳 `f'"{name}"' if any([" " in name, "[" in name]) else name`。
- 例子：find_special_use_folder(['(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"'], "\\Junk", []) -> '"[Gmail]/Spam"'；find_special_use_folder([], "\\Junk", ["Spam"]) -> "Spam"；find_special_use_folder([], "\\Junk", []) -> ""

### _decode_part
- 拿到：part_text: str（單一 MIME part 的原始字串，含標頭與空行後 body）
- 交出：str | None
- 要做的事：try 執行 `part = email.message_from_string(part_text)` 與 `payload = part.get_payload(decode=True)`，except Exception 回傳 None；若 `not payload` 回傳 None；`charset = part.get_content_charset() or "utf-8"`；try 回傳 `payload.decode(charset, errors="replace")`，except LookupError 回傳 `payload.decode("utf-8", errors="replace")`。
- 例子：_decode_part("Content-Type: text/plain; charset=utf-8\r\n\r\nHello") -> "Hello"；_decode_part("Content-Type: text/plain\r\n\r\n") -> None；_decode_part("") -> None

### _collect_body_parts
- 拿到：raw_rfc822: str
- 交出：list [plain_parts: list[str], html_parts: list[str], failed: bool]
- 要做的事：若 `not raw_rfc822.strip()` 回傳 `[[], [], False]`；`msg = email.message_from_string(raw_rfc822)`；`buckets = {"text/plain": [], "text/html": []}`；`failed = False`；逐一走訪 `msg.walk()` 得 part：`ctype = part.get_content_type()`；若 `ctype not in buckets` 則 continue；`text = _decode_part(part.as_string())`；若 `text is None` 則 `failed = True` 且 continue；`buckets[ctype].append(text)`；回傳 `[buckets["text/plain"], buckets["text/html"], failed]`。
- 例子：_collect_body_parts("Content-Type: text/plain\r\n\r\nHello") -> [["Hello"], [], False]；_collect_body_parts("Content-Type: text/html\r\n\r\n<p>Hi</p>") -> [[], ["<p>Hi</p>"], False]；_collect_body_parts("") -> [[], [], False]

### _html_to_plain
- 拿到：html_text: str
- 交出：str
- 要做的事：用 re.sub(r'<(script|style|noscript)[^>]*>.*?</\1>', '', html_text, flags=re.DOTALL | re.IGNORECASE) 移除 script/style/noscript 區塊；再用 re.sub(r'<[^>]+>', '', text) 移除所有標籤；最後回傳 html.unescape(text)。
- 例子：_html_to_plain("<p>Hello <b>World</b></p>") -> "Hello World"；_html_to_plain("<script>alert(1)</script>Hi") -> "Hi"

### _pick_body
- 拿到：plain_parts: list[str], html_parts: list[str], failed: bool
- 交出：list [body_text: str, body_extraction_failed: bool]
- 要做的事：逐一走訪 plain_parts 得 p：若 p.strip() 非空則回傳 [p, failed]；逐一走訪 html_parts 得 h：text = _html_to_plain(h)；若 text.strip() 非空則回傳 [text, failed]；皆無則回傳 ["", failed]。
- 例子：_pick_body(["Hello"], [], False) -> ["Hello", False]；_pick_body([], ["<p>Hi</p>"], False) -> ["Hi", False]；_pick_body([], [], True) -> ["", True]

### _extract_body
- 拿到：raw_rfc822: str
- 交出：list [body_text: str, body_extraction_failed: bool]
- 要做的事：呼叫 `_collect_body_parts(raw_rfc822)` 得 `plain_parts, html_parts, failed`；呼叫 `_pick_body(plain_parts, html_parts, failed)` 並回傳其結果。
- 例子：_extract_body("Content-Type: text/plain\r\n\r\nHello") -> ["Hello", False]；_extract_body("Content-Type: text/html\r\n\r\n<p>Hi</p>") -> ["Hi", False]；_extract_body("") -> ["", False]

### _extract_attachment_exts
- 拿到：raw_rfc822: str
- 交出：list[str]
- 要做的事：`msg = email.message_from_string(raw_rfc822)`；`exts = []`；逐一走訪 `msg.walk()` 得 part：`fn = part.get_filename()`；若 `not fn` 則 continue；`decoded = decode_mime_header(fn)`；若 `"." not in decoded` 則 continue；`ext = "." + decoded.rsplit(".", 1)[1].lower()`；若 `ext not in exts` 則 `exts.append(ext)`；回傳 `sorted(exts)`。
- 例子：_extract_attachment_exts("Content-Type: multipart/mixed; boundary=B\r\n\r\n--B\r\nContent-Type: text/plain\r\n\r\nHi\r\n--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"a.pdf\"\r\n\r\nPDF\r\n--B--\r\n") -> [".pdf"]；_extract_attachment_exts("Content-Type: text/plain\r\n\r\nHi") -> []；_extract_attachment_exts("") -> []

### _parse_auth_status
- 拿到：auth_results: str
- 交出：str
- 要做的事：若 not auth_results 回傳 "unknown"；lower = auth_results.lower()；若 "spf=fail" in lower 或 "dkim=fail" in lower 或 "dmarc=fail" in lower 回傳 "fail"；若 "=pass" in lower 回傳 "pass"；否則回傳 "unknown"。
- 例子：_parse_auth_status("mx.example.com; spf=pass; dkim=pass") -> "pass"；_parse_auth_status("mx.example.com; spf=fail") -> "fail"；_parse_auth_status("") -> "unknown"

### _parse_year_and_age
- 拿到：date_header: str, now_utc_iso: str
- 交出：list [year: int, age_days: int]
- 要做的事：try now = datetime.fromisoformat(now_utc_iso.replace("Z", "+00:00")) except ValueError now = datetime.now(timezone.utc)；若 not date_header 回傳 [now.year, 0]；try dt = email.utils.parsedate_to_datetime(date_header) except (TypeError, ValueError) 回傳 [now.year, 0]；若 dt is None 回傳 [now.year, 0]；若 dt.tzinfo is None 則 dt = dt.replace(tzinfo=timezone.utc)；age = max(0, (now - dt).days)；回傳 [dt.year, age]。
- 例子：_parse_year_and_age("Mon, 01 Jan 2024 00:00:00 +0000", "2024-06-01T00:00:00Z") -> [2024, 152]；_parse_year_and_age("", "2024-06-01T00:00:00Z") -> [2024, 0]

### _is_safe_unsub_target
- 拿到：s: str
- 交出：bool
- 要做的事：回傳 s.startswith("https://") or s.startswith("mailto:")。
- 例子：_is_safe_unsub_target("https://example.com") -> True；_is_safe_unsub_target("mailto:a@b.com") -> True；_is_safe_unsub_target("http://example.com") -> False

### _pick_unsubscribe_url
- 拿到：list_unsub_raw: str
- 交出：str
- 要做的事：若 not list_unsub_raw 回傳 ""；matches = re.findall(r'<([^>]+)>', list_unsub_raw)；若 matches 非空：逐一走訪 m：target = m.strip()；若 _is_safe_unsub_target(target) 回傳 target；迴圈結束回傳 ""；若無角括號：stripped = list_unsub_raw.strip()；若 _is_safe_unsub_target(stripped) 回傳 stripped；否則回傳 ""。
- 例子：_pick_unsubscribe_url("<https://example.com/unsub>, <mailto:unsub@example.com>") -> "https://example.com/unsub"；_pick_unsubscribe_url("https://example.com/unsub") -> "https://example.com/unsub"；_pick_unsubscribe_url("") -> ""

### _is_bulk_auto
- 拿到：raw_rfc822: str, has_unsub: bool
- 交出：bool
- 要做的事：若 has_unsub 回傳 True；`msg = email.message_from_string(raw_rfc822)`；`precedence = (msg.get("Precedence") or "").strip().lower()`；回傳 `precedence in ("bulk", "list", "junk")`。
- 例子：_is_bulk_auto("Precedence: bulk\r\n\r\n", False) -> True；_is_bulk_auto("", True) -> True；_is_bulk_auto("", False) -> False

### _build_core_dict
- 拿到：uid: str, thread_id: str, labels: list[str], is_starred: bool, from_raw: str, subject: str, body_raw: str, body_failed: bool, attachment_exts: list[str], auth_status: str, year: int, age_days: int, user_replied: bool, has_unsub: bool, unsub_url: str, is_bulk_auto: bool, in_spam: bool
- 交出：dict
- 要做的事：回傳 dict，keys 依序為 message_id = f"imap:{uid}"、thread_id = thread_id if thread_id else f"imap_t:{uid}"、from_raw、subject、body_raw、labels = labels if labels else ["INBOX"]、attachment_exts、in_spam、is_starred、user_replied、has_list_unsubscribe = has_unsub、is_bulk_auto、auth_status、age_days、parse_error = ""、body_extraction_failed = body_failed、year、unsubscribe_url = unsub_url。
- 例子：_build_core_dict("123", "456", ["INBOX"], False, "a@b.com", "Hi", "Body", False, [], "unknown", 2024, 10, False, False, "", False, False) -> {"message_id": "imap:123", "thread_id": "456", "from_raw": "a@b.com", "subject": "Hi", "body_raw": "Body", "labels": ["INBOX"], "attachment_exts": [], "in_spam": False, "is_starred": False, "user_replied": False, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "unknown", "age_days": 10, "parse_error": "", "body_extraction_failed": False, "year": 2024, "unsubscribe_url": ""}

### parse_rfc822_text_to_core
- 拿到：uid: str, thread_id: str, labels: list[str], is_starred: bool, raw_rfc822: str, now_utc_iso: str, sent_thread_ids: list[str], in_spam: bool
- 交出：dict
- 要做的事：`msg = email.message_from_string(raw_rfc822)`；`body_raw, body_failed = _extract_body(raw_rfc822)`；`unsub_url = _pick_unsubscribe_url(msg.get("List-Unsubscribe", ""))`；`has_unsub = bool(unsub_url)`；`year, age_days = _parse_year_and_age(msg.get("Date", ""), now_utc_iso)`；`replied = any(["SENT" in labels, all([bool(thread_id), thread_id in sent_thread_ids])])`；以位置參數呼叫並回傳 `_build_core_dict(uid, thread_id, labels, is_starred, decode_mime_header(msg.get("From", "")), decode_mime_header(msg.get("Subject", "")), body_raw, body_failed, _extract_attachment_exts(raw_rfc822), _parse_auth_status(msg.get("Authentication-Results", "")), year, age_days, replied, has_unsub, unsub_url, _is_bulk_auto(raw_rfc822, has_unsub), in_spam)`。
- 例子：parse_rfc822_text_to_core("123", "456", ["INBOX"], False, "From: alice@example.com\r\nSubject: Hello\r\nDate: Mon, 01 Jan 2024 00:00:00 +0000\r\nContent-Type: text/plain\r\n\r\nBody text", "2024-06-01T00:00:00Z", [], False) -> {"message_id": "imap:123", "thread_id": "456", "from_raw": "alice@example.com", "subject": "Hello", "body_raw": "Body text", "labels": ["INBOX"], "attachment_exts": [], "in_spam": False, "is_starred": False, "user_replied": False, "has_list_unsubscribe": False, "is_bulk_auto": False, "auth_status": "unknown", "age_days": 152, "parse_error": "", "body_extraction_failed": False, "year": 2024, "unsubscribe_url": ""}

## Requirement Coverage
- 1: decode_mime_header
- 2: parse_imap_meta_line, _split_imap_tokens, _normalize_label
- 3: find_special_use_folder
- 4: parse_rfc822_text_to_core, _build_core_dict, _extract_attachment_exts, _extract_body, _collect_body_parts, _pick_body, _decode_part, _html_to_plain, _parse_auth_status, _parse_year_and_age, _pick_unsubscribe_url, _is_safe_unsub_target, _is_bulk_auto
