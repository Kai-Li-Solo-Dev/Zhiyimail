### html_to_plain_text
- 拿到：html_text: str
- 交出：str
- 要做的事：若 html_text 為空或僅空白則回傳 ""；用 re.sub 移除 `<script>...</script>`、`<style>...</style>`、`<noscript>...</noscript>` 區塊（re.IGNORECASE | re.DOTALL）；用 re.sub 將 `</?(?:br|p|div|li|tr|h[1-6])\b[^>]*>` 替換為 "\n"（re.IGNORECASE）；用 re.sub 移除剩餘 `<[^>]+>` 標籤；用 html.unescape 還原實體；回傳結果字串。
- 例子：`"<p>Hello</p><script>x</script>World"` → `"\nHello\nWorld"`

### _decode_b64url
- 拿到：data: str
- 交出：str
- 要做的事：計算 padding = (-len(data)) % 4；padded = (data + "=" * padding).replace("-", "+").replace("_", "/")；在 try 內用 base64.b64decode(padded, validate=True) 嚴格解碼並以 .decode("utf-8", errors="replace") 轉字串回傳；except Exception as exc 則 raise ValueError(str(exc)) from exc。
- 例子：`"SGVsbG8"` → `"Hello"`

### _flatten_parts
- 拿到：payload: dict
- 交出：list[dict]
- 要做的事：result = [payload]；對 payload.get("parts") or [] 中每個 part 遞迴呼叫 _flatten_parts(part) 並 extend 到 result；回傳 result。
- 例子：`{"mimeType":"text/plain"}` → `[{"mimeType":"text/plain"}]`

### _collect_parts_data
- 拿到：parts: list[dict]
- 交出：list [exts: list[str], plain: list[str], htmls: list[str], failed: bool]
- 要做的事：初始化 exts=set()、buckets={"text/plain": [], "text/html": []}、failed=False；對 parts 中每個 part：取 fn = str(part.get("filename", ""))，若 "." in fn 則 exts.add("." + fn.rsplit(".", 1)[1].lower())；取 bucket = buckets.get(part.get("mimeType", ""))、body = part.get("body") or {}、data = body.get("data", "")；若 all([bucket is not None, bool(data)]) 則在 try 內 bucket.append(_decode_b64url(data))，except Exception 設 failed=True；回傳 [sorted(exts), buckets["text/plain"], buckets["text/html"], failed]。
- 例子：`[{"filename":"a.PDF","mimeType":"text/plain","body":{"data":"SGVsbG8"}}]` → `[[".pdf"], ["Hello"], [], False]`

### extract_body_and_attachments
- 拿到：payload: dict
- 交出：list [body_text: str, attachment_exts: list[str], body_extraction_failed: bool]
- 要做的事：呼叫 _collect_parts_data(_flatten_parts(payload)) 得 exts, plain, htmls, failed；用 list(filter(None, plain)) 與 list(filter(None, htmls)) 過濾非空字串；body = "\n".join(plain) if plain else "\n".join(map(html_to_plain_text, htmls))；回傳 [body, exts, failed]。
- 例子：`{"mimeType":"text/plain","body":{"data":"SGVsbG8"}}` → `["Hello", [], False]`

### _is_safe_unsub_target
- 拿到：s: str
- 交出：bool
- 要做的事：若 not all([bool(s), not any(map(str.isspace, s)), min(map(ord, s), default=0) >= 32]) 回傳 False；若 s.startswith("https://") 回傳 "." in s[8:].split("/")[0].split("?")[0]；若 s.startswith("mailto:") 取 addr = s[7:].split("?")[0] 並回傳 all([addr.count("@") == 1, "." in addr.split("@")[-1]])；其餘回傳 False。
- 例子：`"https://example.com/unsub"` → `True`；`"http://x"` → `False`

### pick_unsubscribe_url
- 拿到：list_unsubscribe_raw: str
- 交出：str
- 要做的事：若 raw 為空回傳 ""；用 re.findall(r'<([^>]*)>', raw) 取 candidates；若 candidates 非空：依序對每個 c 呼叫 _is_safe_unsub_target(c)，第一個 True 則回傳 c；若無安全候選回傳 candidates[0]；若無角括號回傳 raw.strip()。
- 例子：`"<http://a>, <https://b.com/x>"` → `"https://b.com/x"`

### _get_headers
- 拿到：msg: dict
- 交出：dict
- 要做的事：headers = {}；對 (msg.get("payload") or {}).get("headers") or [] 中每個 h：name = (h.get("name") or "").lower()；headers[name] = h.get("value") or ""（例如將 `From`、`Subject`、`List-Unsubscribe` 正規化為小寫鍵 `from`、`subject`、`list-unsubscribe`）；回傳 headers。
- 例子：`{"payload":{"headers":[{"name":"From","value":"a@b"}]}}` → `{"from":"a@b"}`

### _parse_auth_status
- 拿到：auth_results: str
- 交出：str
- 要做的事：若 auth_results 為空回傳 "unknown"；lower = auth_results.lower()；若 "spf=fail" in lower 或 "dkim=fail" in lower 或 "dmarc=fail" in lower 回傳 "fail"；若 "=pass" in lower 回傳 "pass"；否則回傳 "unknown"。
- 例子：`"spf=fail dkim=pass"` → `"fail"`

### _parse_date_header
- 拿到：headers: dict
- 交出：str | None
- 要做的事：date_hdr = headers.get("date","")；若空回傳 None；try dt = email.utils.parsedate_to_datetime(date_hdr)；except Exception 回傳 None；若 dt.tzinfo is None 則 dt = dt.replace(tzinfo=timezone.utc)；回傳 dt.isoformat()。
- 例子：`{"date":"Mon, 01 Jan 2024 00:00:00 +0000"}` → `"2024-01-01T00:00:00+00:00"`

### _parse_year_and_age
- 拿到：msg: dict, now_utc_iso: str
- 交出：list [year: int, age_days: int]
- 要做的事：now = datetime.fromisoformat(now_utc_iso.replace("Z","+00:00"))；dt = None；internal = msg.get("internalDate")；若 internal 非空：try dt = datetime.fromtimestamp(int(internal)/1000, tz=timezone.utc)；except Exception: dt = None；若 dt is None：iso = _parse_date_header(_get_headers(msg))；若 iso 非 None：dt = datetime.fromisoformat(iso)；若 dt is None 回傳 [now.year, 0]；回傳 [dt.year, max(0, (now - dt).days)]。
- 例子：`({"internalDate":"1704067200000"}, "2024-01-02T00:00:00Z")` → `[2024, 1]`

### _normalize_flags
- 拿到：msg: dict, headers: dict, labels: list[str], thread_id: str, sent_thread_ids: list[str]
- 交出：dict
- 要做的事：unsub_raw = headers.get("list-unsubscribe","")；sent_set = set(sent_thread_ids)；precedence = headers.get("precedence","").lower()；回傳 dict 含 in_spam = "SPAM" in labels、is_starred = "STARRED" in labels、user_replied = ("SENT" in labels) or (bool(thread_id) and thread_id in sent_set)、has_list_unsubscribe = bool(unsub_raw)、is_bulk_auto = bool(unsub_raw) or "list-id" in headers or precedence in ("bulk","list","junk")、auth_status = _parse_auth_status(headers.get("authentication-results",""))、unsubscribe_url = pick_unsubscribe_url(unsub_raw)。
- 例子：`({}, {"list-unsubscribe":"<https://x.com/u>"}, [], "", [])` → `{"in_spam":False,"is_starred":False,"user_replied":False,"has_list_unsubscribe":True,"is_bulk_auto":True,"auth_status":"unknown","unsubscribe_url":"https://x.com/u"}`

### normalize_gmail_message
- 拿到：msg: dict, now_utc_iso: str, sent_thread_ids: list[str]
- 交出：dict
- 要做的事：headers = _get_headers(msg)；labels = msg.get("labelIds") or []；thread_id = msg.get("threadId","")；body, exts, failed = extract_body_and_attachments(msg.get("payload") or {})；若 body 為空且 failed 為 False 則 body = msg.get("snippet","") or ""；year, age_days = _parse_year_and_age(msg, now_utc_iso)；out = dict 含 message_id=msg.get("id","")、thread_id、from_raw=headers.get("from","")、subject=headers.get("subject","")、body_raw=body、labels、attachment_exts=exts、age_days、parse_error=False、body_extraction_failed=failed、year；out.update(_normalize_flags(msg, headers, labels, thread_id, sent_thread_ids))；回傳 out。
- 例子：`({"id":"m1","threadId":"t1","labelIds":["INBOX"],"internalDate":"1704067200000","snippet":"snip","payload":{"mimeType":"text/plain","headers":[{"name":"From","value":"a@b.com"},{"name":"Subject","value":"Hi"},{"name":"List-Unsubscribe","value":"<https://x.com/u>"},{"name":"Authentication-Results","value":"spf=pass"}],"body":{"data":"SGVsbG8"}}}, "2024-01-02T00:00:00Z", [])` → `{"message_id":"m1","thread_id":"t1","from_raw":"a@b.com","subject":"Hi","body_raw":"Hello","labels":["INBOX"],"attachment_exts":[],"age_days":1,"parse_error":False,"body_extraction_failed":False,"year":2024,"in_spam":False,"is_starred":False,"user_replied":False,"has_list_unsubscribe":True,"is_bulk_auto":True,"auth_status":"pass","unsubscribe_url":"https://x.com/u"}`

### collect_custom_label_names
- 拿到：operations: list[dict]
- 交出：list[str]
- 要做的事：names = set()；對 operations 中每個 op：labels = (op.get("add_labels") or []) + (op.get("remove_labels") or [])；names.update(set(labels) - SYSTEM_LABELS)；回傳 sorted(names)。
- 例子：`[{"add_labels":["Zhiyi-ToDelete","INBOX"]}]` → `["Zhiyi-ToDelete"]`

### make_wal_record
- 拿到：plan_hash: str, message_id: str, added: list[str], removed: list[str], status: str, error: str = ""
- 交出：dict
- 要做的事：VALID = {"PENDING","APPLIED","FAILED","ROLLED_BACK"}；若 status not in VALID 則 raise ValueError(f"invalid status: {status}")；rec = {"plan_hash": plan_hash, "message_id": message_id, "added": list(added), "removed": list(removed), "status": status}；若 error 非空則 rec["error"] = error；回傳 rec。
- 例子：`("h","m",["A"],[],"APPLIED")` → `{"plan_hash":"h","message_id":"m","added":["A"],"removed":[],"status":"APPLIED"}`

### compute_rollback_actions
- 拿到：wal_lines: list[str]
- 交出：list[dict]
- 要做的事：records = list(map(json.loads, filter(str.strip, wal_lines)))；seen, actions = set(), []；對 reversed(records) 中每個 rec：mid = rec.get("message_id")；若 mid in seen 則 continue；seen.add(mid)；若 rec.get("status") in ("APPLIED", "PENDING") 則 actions.append({"message_id": mid, "add_labels": list(rec.get("removed") or []), "remove_labels": list(rec.get("added") or [])})；回傳 actions。
- 例子：`['{"message_id":"m","added":["A"],"removed":[],"status":"APPLIED"}']` → `[{"message_id":"m","add_labels":[],"remove_labels":["A"]}]`

## Requirement Coverage
- 1: html_to_plain_text
- 2: extract_body_and_attachments, _collect_parts_data, _flatten_parts, _decode_b64url
- 3: pick_unsubscribe_url, _is_safe_unsub_target
- 4: normalize_gmail_message, _get_headers, _parse_auth_status, _parse_date_header, _parse_year_and_age, _normalize_flags
- 5: collect_custom_label_names
- 6: make_wal_record, compute_rollback_actions
