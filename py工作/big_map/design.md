# big_map 設計（Layer 1 純邏輯零 I/O）

全部函式僅使用 `import.txt` 共用常數與 `re`、`collections.Counter`。所有回傳值皆為 JSON 可序列化之 `dict` / `list` / `str` / `bool` / `int` / `float`。

## 共用常數（已在 import.txt 定義）
- `SOCIAL_DOMAINS`, `HR_DOMAINS`, `DEV_DOMAINS`, `DUAL_PREFIXES`

---

### _parse_from_addr
- 拿到：from_raw: str | None
- 交出：list[str]，固定長度 2，格式 `[addr, domain]`
- 要做的事：`s = (from_raw or "").strip()`；若 `"<" in s and ">" in s` 則 `addr = s[s.index("<")+1 : s.index(">")].strip().lower()`，否則 `addr = s.lower()`；若 `"@" in addr` 則 `domain = addr.split("@", 1)[1]`，否則 `domain = ""`；回傳 `[addr, domain]`。
- 例子：
  - `_parse_from_addr("Alice <Alice@Example.COM>")` → `["alice@example.com", "example.com"]`
  - `_parse_from_addr("bob@test.com")` → `["bob@test.com", "test.com"]`
  - `_parse_from_addr(None)` → `["", ""]`
  - `_parse_from_addr("no-at-sign")` → `["no-at-sign", ""]`

### _dual_prefix
- 拿到：addr: str | None
- 交出：bool
- 要做的事：`local = (addr or "").split("@")[0].lower()`；回傳 `local in DUAL_PREFIXES`。
- 例子：
  - `_dual_prefix("notice@x.com")` → `True`
  - `_dual_prefix("No-Reply@x.com")` → `True`
  - `_dual_prefix("alice@x.com")` → `False`
  - `_dual_prefix(None)` → `False`

### _bucket_a
- 拿到：labels: list[str], domain: str
- 交出：str（空字串代表未命中此段）
- 要做的事：依序做 early-return：若 `"SPAM" in labels` 回 `"SpamFolder"`；若 `re.search(r'\.gov($|\.)', domain)` 回 `"FinanceImportant(Gov)"`；若 `"CATEGORY_SOCIAL" in labels or domain in SOCIAL_DOMAINS` 回 `"Social"`；若 `domain in HR_DOMAINS` 回 `"HR"`；否則回 `""`。
- 例子：
  - `_bucket_a(["SPAM"], "x.com")` → `"SpamFolder"`
  - `_bucket_a([], "dept.gov.tw")` → `"FinanceImportant(Gov)"`
  - `_bucket_a([], "linkedin.com")` → `"Social"`
  - `_bucket_a([], "104.com.tw")` → `"HR"`
  - `_bucket_a([], "example.com")` → `""`

### _bucket_b
- 拿到：labels: list[str], domain: str, has_unsub: bool, subject: str
- 交出：str（空字串代表未命中此段）
- 要做的事：依序做 early-return：若 `re.search(r'bank|cathay|fubon|esunbank|sinopac|yuanta|bok\.com\.tw', domain)` 回 `"FinanceRelated"`；若 `domain in DEV_DOMAINS` 回 `"SystemDevNotice"`；**REQ-7**：若 `has_unsub or "CATEGORY_PROMOTIONS" in labels`（即 `has_list_unsubscribe` 為真或 `"CATEGORY_PROMOTIONS"` 在 `labels`），則內層再判 `re.search(r'優惠|折扣|特賣|sale|% off|promo|deal', subject.lower())`（主旨不區分大小寫）成立回 `"PromoNewsletter"`，否則回 `"ContentNewsletter"`；若不屬於訂閱/促銷分支則回 `""`（交由外層往 REQ-8 的 `"HumanOrOther"` 落底）。
- 例子：
  - `_bucket_b([], "mybank.com", False, "x")` → `"FinanceRelated"`
  - `_bucket_b([], "github.com", False, "x")` → `"SystemDevNotice"`
  - `_bucket_b([], "shop.com", True, "大優惠 50% off")` → `"PromoNewsletter"`
  - `_bucket_b([], "news.com", True, "weekly update")` → `"ContentNewsletter"`
  - `_bucket_b([], "example.com", False, "hi")` → `""`

### _rough_bucket
- 拿到：labels: list[str], domain: str, has_unsub: bool, subject: str
- 交出：str（8 桶之一）
- 要做的事：回傳 `_bucket_a(labels, domain) or _bucket_b(labels, domain, has_unsub, subject) or "HumanOrOther"`；亦即依序嘗試 bucket_a（REQ-3 子項 1-4）、bucket_b（REQ-3 子項 5-7），**REQ-8**：以上皆未命中時其餘一律落到 `"HumanOrOther"`。
- 例子：
  - `_rough_bucket(["SPAM"], "x.com", False, "hi")` → `"SpamFolder"`
  - `_rough_bucket([], "example.com", False, "hi")` → `"HumanOrOther"`
  - `_rough_bucket([], "shop.com", True, "SALE 30%")` → `"PromoNewsletter"`

### _bucket_counts
- 拿到：rows: list[dict]
- 交出：dict[str, int]
- 要做的事：使用 `Counter` 走一次 `for r in rows` 累加 `r.get("rough_bucket", "") or ""`（鍵名隨輸入動態決定，例如 `SpamFolder`、`Social`、`HR`、`PromoNewsletter`、`HumanOrOther`、`FinanceImportant(Gov)`、`FinanceRelated`、`SystemDevNotice`）；回傳 `dict(counter)`（不加任何未出現的桶）。
- 例子：
  - `_bucket_counts([{"rough_bucket": "A"}, {"rough_bucket": "A"}, {"rough_bucket": "B"}])` → `{"A": 2, "B": 1}`
  - `_bucket_counts([])` → `{}`

### _year_counts
- 拿到：rows: list[dict]
- 交出：dict[str, int]（依年份字串排序）
- 要做的事：使用 `Counter` 走一次 `for r in rows`：`y = r.get("year", 0)`，僅當 `y` 為 truthy 時 `counter[str(y)] += 1`（跳過 0/None/缺；鍵名隨輸入 `str(y)` 動態決定，例如 `"-1"`、`"10"`、`"2023"`、`"True"`）；回傳 `dict(sorted(counter.items()))`（依 key 字串字典序）。
- 例子：
  - `_year_counts([{"year": 2024}, {"year": 2022}, {"year": 2024}, {"year": 0}])` → `{"2022": 1, "2024": 2}`
  - `_year_counts([])` → `{}`

### _domain_stats
- 拿到：rows: list[dict]
- 交出：dict[str, dict]，每個 domain 對應 `{"count": int, "old_2y_count": int, "years": list[int], "buckets": dict[str,int], "dual": bool}`
- 要做的事：建立 `stats = {}` 與 `year_sets = {}`；走一次 `for r in rows`：`d = r.get("from_domain") or "(unknown)"`（鍵名隨輸入網域動態決定，例如 `a.com`、`b.com`）；用 `entry = stats.setdefault(d, {"count": 0, "old_2y_count": 0, "years": [], "buckets": {}, "dual": False})` 與 `ys = year_sets.setdefault(d, set())`；`entry["count"] += 1`；`entry["old_2y_count"] += int(bool(r.get("is_old_2y")))`；`b = str(r.get("rough_bucket", ""))` 並 `entry["buckets"][b] = entry["buckets"].get(b, 0) + 1`；`entry["dual"] = any([entry["dual"], _dual_prefix(r.get("from_addr", ""))])`；`y = r.get("year", 0)`，若 `y` 則 `ys.add(y)`；最後 `for d in stats` 設 `stats[d]["years"] = sorted(year_sets[d])` 並回傳 `stats`。
- 例子：
  - rows = `[{"from_domain": "x.com", "is_old_2y": True, "rough_bucket": "A", "from_addr": "notice@x.com", "year": 2022}, {"from_domain": "x.com", "is_old_2y": False, "rough_bucket": "B", "from_addr": "u@x.com", "year": 2024}]` → `{"x.com": {"count": 2, "old_2y_count": 1, "years": [2022, 2024], "buckets": {"A": 1, "B": 1}, "dual": True}}`
  - `_domain_stats([])` → `{}`

### _top_domains
- 拿到：stats: dict, top_n: int, total: int（total 用於 share_pct 分母，通常為 `len(rows)`）
- 交出：list[dict]，每筆含 `domain, count, share_pct, old_2y_count, rough_bucket, year_span, dual_purpose_sender, drill_down_query, old_drill_down_query`
- 要做的事：`items = sorted(stats.items(), key=lambda kv: (-kv[1]["count"], kv[0]))`；`for domain, s in items[:int(top_n)]`：`buckets = s.get("buckets", {})`；`top_bucket = sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if buckets else ""`；`share = round(s["count"] * 100.0 / total, 1) if total else 0.0`；`ys = s.get("years", [])`；`span = "" if not ys else (str(ys[0]) if len(ys) == 1 else f"{ys[0]}-{ys[-1]}")`；append dict 且 `drill_down_query = f"from:{domain}"`、`old_drill_down_query = f"from:{domain} older_than:2y"`。
- 例子：
  - stats = `{"x.com": {"count": 2, "old_2y_count": 1, "years": [2022, 2024], "buckets": {"A": 1, "B": 1}, "dual": True}}`, top_n=5, total=3 → `[{"domain": "x.com", "count": 2, "share_pct": 66.7, "old_2y_count": 1, "rough_bucket": "A", "year_span": "2022-2024", "dual_purpose_sender": True, "drill_down_query": "from:x.com", "old_drill_down_query": "from:x.com older_than:2y"}]`
  - `_top_domains({}, 5, 0)` → `[]`

### _render_top_domains_table
- 拿到：top_domains: list[dict]
- 交出：list[str]（Markdown 表格列）
- 要做的事：先以固定兩行表頭開頭：`"| # | Domain | Count | Share% | 2y+ | Bucket | Years | Dual | Check |"` 與 `"| --- | --- | --- | --- | --- | --- | --- | --- | --- |"`；`for i, d in enumerate(top_domains, 1)`：`years = d.get("year_span", "") or "-"`；`dual = "⚠️" if d.get("dual_purpose_sender") else "-"`；`q = d.get("drill_down_query", "")`；append 單列 `f"| {i} | {d.get('domain','')} | {d.get('count',0)} | {d.get('share_pct',0.0)} | {d.get('old_2y_count',0)} | {d.get('rough_bucket','')} | {years} | {dual} | `zhiyimail check '{q}'` |"`。
- 例子：
  - `_render_top_domains_table([{"domain": "x.com", "count": 1, "share_pct": 100.0, "old_2y_count": 0, "rough_bucket": "A", "year_span": "2024", "dual_purpose_sender": False, "drill_down_query": "from:x.com"}])` → `["| # | Domain | Count | Share% | 2y+ | Bucket | Years | Dual | Check |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |", "| 1 | x.com | 1 | 100.0 | 0 | A | 2024 | - | `zhiyimail check 'from:x.com'` |"]`
  - `_render_top_domains_table([])` → 只回傳 2 行表頭。

### _render_rescue_items
- 拿到：items: list[dict], origin_folders: dict, kind: str（`"review"` 或 `"phish"`）
- 交出：list[str]
- 要做的事：`for r in items`：`mid = r.get("message_id", "")`；`src = origin_folders.get(mid, "SPAM")`；若 `kind == "phish"` 則 `suffix = "auth=fail"`，否則 `suffix = f"rule={r.get('rule_id','')}"`；append `f"- [{src}] {r.get('from_addr','')} | {r.get('subject','')} | {suffix}"`。
- 例子：
  - `_render_rescue_items([{"message_id": "m1", "from_addr": "a@x.com", "subject": "Hi", "rule_id": "R1"}], {"m1": "TRASH"}, "review")` → `["- [TRASH] a@x.com | Hi | rule=R1"]`
  - `_render_rescue_items([{"message_id": "m2", "from_addr": "b@y.com", "subject": "C"}], {}, "phish")` → `["- [SPAM] b@y.com | C | auth=fail"]`

### compute_pending_ids
- 拿到：all_ids: list[str] | None, done_ids: list[str] | None
- 交出：list[str]
- 要做的事：`done = set(done_ids or [])`；`seen = set()`；走一次 `for mid in (all_ids or [])`：若 `mid in done or mid in seen` 則 `continue`，否則 `seen.add(mid); out.append(mid)`；保留原順序與去重（僅保留首次出現）；回傳 `out`。
- 例子：
  - `compute_pending_ids(["a", "b", "a", "c"], ["b"])` → `["a", "c"]`
  - `compute_pending_ids([], ["x"])` → `[]`
  - `compute_pending_ids(None, None)` → `[]`
  - `compute_pending_ids(["a", "b"], ["a", "b"])` → `[]`

### is_domain_scope_complete
- 拿到：query: str | None, scan_complete: bool
- 交出：bool
- 要做的事：若 `scan_complete is not True` 立即回 `False`；`q = (query or "").lower()`；`for kw in ("older_than:", "newer_than:", "before:", "after:")`：若 `kw in q` 回 `False`；否則回 `True`。
- 例子：
  - `is_domain_scope_complete("from:x.com", True)` → `True`
  - `is_domain_scope_complete("from:x.com older_than:2y", True)` → `False`
  - `is_domain_scope_complete("AFTER:2024/01/01", True)` → `False`
  - `is_domain_scope_complete("from:x.com", False)` → `False`
  - `is_domain_scope_complete(None, True)` → `True`

### classify_metadata_row
- 拿到：norm_msg: dict | None, now_year: int
- 交出：dict（keys: message_id, thread_id, from_addr, from_domain, subject, year, is_old_2y, has_list_unsubscribe, unsubscribe_url, rough_bucket）
- 要做的事：`raw = norm_msg if isinstance(norm_msg, dict) else {}`；`vals = {k: ("" if v is None else v) for k, v in raw.items()}`；`from_addr, from_domain = _parse_from_addr(vals.get("from_raw", ""))`；`subject = vals.get("subject", "")`；`labels = vals.get("labels", [])`；`try: year = int(vals.get("year", 0))`、`except (ValueError, TypeError): year = 0`；`has_unsub = bool(vals.get("has_list_unsubscribe", False))`；`is_old = all([year > 0, now_year - year >= 2])`；回傳 dict 含 `message_id=vals.get("message_id", "")`, `thread_id=vals.get("thread_id", "")`, `from_addr`, `from_domain`, `subject`, `year`, `is_old_2y=is_old`, `has_list_unsubscribe=has_unsub`, `unsubscribe_url=vals.get("unsubscribe_url", "")`, `rough_bucket=_rough_bucket(labels, from_domain, has_unsub, subject)`。
- 例子：
  - `classify_metadata_row({"message_id": "m1", "thread_id": "t1", "from_raw": "Alice <Alice@Example.COM>", "subject": "Hello", "labels": ["INBOX"], "year": 2024, "has_list_unsubscribe": False, "unsubscribe_url": ""}, 2026)` → `{"message_id": "m1", "thread_id": "t1", "from_addr": "alice@example.com", "from_domain": "example.com", "subject": "Hello", "year": 2024, "is_old_2y": True, "has_list_unsubscribe": False, "unsubscribe_url": "", "rough_bucket": "HumanOrOther"}`
  - `classify_metadata_row({"message_id": "m2", "thread_id": "t2", "from_raw": "promo@shop.com", "subject": "大優惠 50% off", "labels": ["SPAM"], "year": 2025, "has_list_unsubscribe": True, "unsubscribe_url": "https://u"}, 2026)` → `{"message_id": "m2", "thread_id": "t2", "from_addr": "promo@shop.com", "from_domain": "shop.com", "subject": "大優惠 50% off", "year": 2025, "is_old_2y": False, "has_list_unsubscribe": True, "unsubscribe_url": "https://u", "rough_bucket": "SpamFolder"}`
  - `classify_metadata_row(None, 2026)` → `{"message_id": "", "thread_id": "", "from_addr": "", "from_domain": "", "subject": "", "year": 0, "is_old_2y": False, "has_list_unsubscribe": False, "unsubscribe_url": "", "rough_bucket": "HumanOrOther"}`

### build_big_map_summary
- 拿到：rows: list[dict] | None, target_total: int, top_n: int
- 交出：dict（mode, can_generate_cleanup_plan, scanned_total, target_total, complete, bucket_counts, year_counts, top_domains）
- 要做的事：`rows = rows or []`；`target = int(target_total)`；`scanned = len(rows)`；`stats = _domain_stats(rows)`；回傳 dict：`"mode": "MAP_ONLY"`、`"can_generate_cleanup_plan": False`、`"scanned_total": scanned`、`"target_total": target`、`"complete": scanned >= target`、`"bucket_counts": _bucket_counts(rows)`、`"year_counts": _year_counts(rows)`、`"top_domains": _top_domains(stats, int(top_n), scanned)`。
- 例子：
  - `build_big_map_summary([], 10, 5)` → `{"mode": "MAP_ONLY", "can_generate_cleanup_plan": False, "scanned_total": 0, "target_total": 10, "complete": False, "bucket_counts": {}, "year_counts": {}, "top_domains": []}`
  - `build_big_map_summary([{"from_domain": "x.com", "is_old_2y": True, "rough_bucket": "A", "from_addr": "u@x.com", "year": 2024}, {"from_domain": "x.com", "is_old_2y": False, "rough_bucket": "B", "from_addr": "v@x.com", "year": 2022}, {"from_domain": "y.com", "is_old_2y": False, "rough_bucket": "A", "from_addr": "w@y.com", "year": 2024}], 3, 2)` → `{"mode": "MAP_ONLY", "can_generate_cleanup_plan": False, "scanned_total": 3, "target_total": 3, "complete": True, "bucket_counts": {"A": 2, "B": 1}, "year_counts": {"2022": 1, "2024": 2}, "top_domains": [{"domain": "x.com", "count": 2, "share_pct": 66.7, "old_2y_count": 1, "rough_bucket": "A", "year_span": "2022-2024", "dual_purpose_sender": False, "drill_down_query": "from:x.com", "old_drill_down_query": "from:x.com older_than:2y"}, {"domain": "y.com", "count": 1, "share_pct": 33.3, "old_2y_count": 0, "rough_bucket": "A", "year_span": "2024", "dual_purpose_sender": False, "drill_down_query": "from:y.com", "old_drill_down_query": "from:y.com older_than:2y"}]}`

### render_big_map_markdown
- 拿到：big_map: dict | None
- 交出：str（精簡 Markdown，末尾一個 `"\n"`）
- 要做的事：`bm = big_map or {}`；建立 `lines = ["# ZhiyiMail BIG_MAP (MAP_ONLY)", "", f"- Mode: {bm.get('mode', 'MAP_ONLY')}", f"- Progress: {bm.get('scanned_total', 0)}/{bm.get('target_total', 0)} (complete={bm.get('complete', False)})", "", "## Rough Buckets", "| Bucket | Count |", "| --- | --- |"]`；`for b, c in sorted(bm.get("bucket_counts", {}).items()): lines.append(f"| {b} | {c} |")`；`lines.extend(["", "## Top Sender Domains"])`；`lines.extend(_render_top_domains_table(bm.get("top_domains", [])))`；`lines.extend(["", "## Year Hot Zones", "| Year | Count |", "| --- | --- |"])`；`for y, c in bm.get("year_counts", {}).items(): lines.append(f"| {y} | {c} |")`；回傳 `"\n".join(lines) + "\n"`。
- 例子：
  輸入 big_map = `{"mode": "MAP_ONLY", "can_generate_cleanup_plan": False, "scanned_total": 3, "target_total": 10, "complete": False, "bucket_counts": {"HumanOrOther": 2, "PromoNewsletter": 1}, "year_counts": {"2022": 1, "2024": 2}, "top_domains": [{"domain": "example.com", "count": 2, "share_pct": 66.7, "old_2y_count": 1, "rough_bucket": "HumanOrOther", "year_span": "2022-2024", "dual_purpose_sender": True, "drill_down_query": "from:example.com", "old_drill_down_query": "from:example.com older_than:2y"}]}`
  預期字串（`\n` 表示換行，結尾多一個 `\n`）：
  `# ZhiyiMail BIG_MAP (MAP_ONLY)\n\n- Mode: MAP_ONLY\n- Progress: 3/10 (complete=False)\n\n## Rough Buckets\n| Bucket | Count |\n| --- | --- |\n| HumanOrOther | 2 |\n| PromoNewsletter | 1 |\n\n## Top Sender Domains\n| # | Domain | Count | Share% | 2y+ | Bucket | Years | Dual | Check |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n| 1 | example.com | 2 | 66.7 | 1 | HumanOrOther | 2022-2024 | ⚠️ | `zhiyimail check 'from:example.com'` |\n\n## Year Hot Zones\n| Year | Count |\n| --- | --- |\n| 2022 | 1 |\n| 2024 | 2 |\n`
  （另一例：`render_big_map_markdown(None)` 仍回傳上述骨架，僅數字皆為 0、各表為空。）

### build_subscriptions_summary
- 拿到：rows: list[dict] | None
- 交出：list[dict]
- 要做的事：`groups = {}`；`for r in (rows or [])`：若 `not r.get("has_list_unsubscribe")` 則 `continue`；`addr = str(r.get("from_addr", "")).lower()`、`url = str(r.get("unsubscribe_url", ""))`、`dom = str(r.get("from_domain", ""))`；`entry = groups.setdefault((addr, url), {"from_addr": addr, "from_domain": dom, "count": 0})`；`entry["count"] += 1`；回傳 `[{"from_addr": g["from_addr"], "from_domain": g["from_domain"], "count": g["count"], "dual_purpose_warning": _dual_prefix(g["from_addr"]), "unsubscribe_url": url, "requires_check_before_auto_archive": True} for (addr, url), g in sorted(groups.items(), key=lambda kv: (-kv[1]["count"], kv[0][0], kv[0][1]))]`。
- 例子：
  - `build_subscriptions_summary([{"from_addr": "notice@x.com", "from_domain": "x.com", "has_list_unsubscribe": True, "unsubscribe_url": "u1"}, {"from_addr": "notice@x.com", "from_domain": "x.com", "has_list_unsubscribe": True, "unsubscribe_url": "u1"}, {"from_addr": "a@y.com", "from_domain": "y.com", "has_list_unsubscribe": False, "unsubscribe_url": "u2"}])` → `[{"from_addr": "notice@x.com", "from_domain": "x.com", "count": 2, "dual_purpose_warning": True, "unsubscribe_url": "u1", "requires_check_before_auto_archive": True}]`
  - `build_subscriptions_summary(None)` → `[]`

### render_subscriptions_markdown
- 拿到：subs: list[dict] | None
- 交出：str（末尾一個 `"\n"`）
- 要做的事：以 list[str] 開頭固定五行：`"# ZhiyiMail SUBS"`、`""`、`"整域自動封存前，必須先對該網域執行 `zhiyimail check 'from:<domain>'` 確認。"`、`""`、`"| From | Domain | Count | Unsub URL | Dual |"`、`"| --- | --- | --- | --- | --- |"`；`for s in (subs or [])`：`dual = "⚠️" if s.get("dual_purpose_warning") else "-"`；append `f"| {s.get('from_addr','')} | {s.get('from_domain','')} | {s.get('count',0)} | {s.get('unsubscribe_url','')} | {dual} |"`；回傳 `"\n".join(lines) + "\n"`。
- 例子：
  - `render_subscriptions_markdown([{"from_addr": "a@x.com", "from_domain": "x.com", "count": 2, "dual_purpose_warning": True, "unsubscribe_url": "https://u", "requires_check_before_auto_archive": True}])` → 字串：`# ZhiyiMail SUBS\n\n整域自動封存前，必須先對該網域執行 `zhiyimail check 'from:<domain>'` 確認。\n\n| From | Domain | Count | Unsub URL | Dual |\n| --- | --- | --- | --- | --- |\n| a@x.com | x.com | 2 | https://u | ⚠️ |\n`
  - `render_subscriptions_markdown(None)` → `# ZhiyiMail SUBS\n\n整域自動封存前，必須先對該網域執行 `zhiyimail check 'from:<domain>'` 確認。\n\n| From | Domain | Count | Unsub URL | Dual |\n| --- | --- | --- | --- | --- |\n`

### render_rescue_markdown
- 拿到：records: list[dict] | None, origin_folders: dict | None
- 交出：str（末尾一個 `"\n"`）
- 要做的事：`recs = sorted(records or [], key=lambda r: r.get("message_id", ""))`；`of = origin_folders or {}`；用 `filter` 切出三段：`review = list(filter(lambda r: r.get("spam_rescue_review") is True, recs))`、`phish = list(filter(lambda r: r.get("phishing_suspect") is True, recs))`、`confirm = list(filter(lambda r: r.get("channel") == "SpamConfirmTrash", recs))`；組裝 `lines = ["# ZhiyiMail RESCUE", "", f"- Review: {len(review)}", f"- Phishing: {len(phish)}", f"- ConfirmTrash: {len(confirm)}", "", "## 建議檢查救回（絕不自動加白名單）", ""] + _render_rescue_items(review, of, "review") + ["", "## ⚠️ 疑似假冒釣魚", ""] + _render_rescue_items(phish, of, "phish") + ["", f"## 確認普通垃圾 ({len(confirm)})"]`；回傳 `"\n".join(lines) + "\n"`。
- 例子：
  - 輸入 records = `[{"message_id": "m2", "from_addr": "b@y.com", "subject": "Click", "rule_id": "R2", "spam_rescue_review": False, "phishing_suspect": True, "channel": "Normal"}, {"message_id": "m1", "from_addr": "a@x.com", "subject": "Hi", "rule_id": "R1", "spam_rescue_review": True, "phishing_suspect": False, "channel": "Normal"}, {"message_id": "m3", "from_addr": "c@z.com", "subject": "Junk", "rule_id": "R3", "spam_rescue_review": False, "phishing_suspect": False, "channel": "SpamConfirmTrash"}]`, origin_folders = `{"m1": "SPAM", "m2": "TRASH", "m3": "SPAM"}`
  預期字串：`# ZhiyiMail RESCUE\n\n- Review: 1\n- Phishing: 1\n- ConfirmTrash: 1\n\n## 建議檢查救回（絕不自動加白名單）\n\n- [SPAM] a@x.com | Hi | rule=R1\n\n## ⚠️ 疑似假冒釣魚\n\n- [TRASH] b@y.com | Click | auth=fail\n\n## 確認普通垃圾 (1)\n`
  - `render_rescue_markdown(None, None)` → `# ZhiyiMail RESCUE\n\n- Review: 0\n- Phishing: 0\n- ConfirmTrash: 0\n\n## 建議檢查救回（絕不自動加白名單）\n\n\n## ⚠️ 疑似假冒釣魚\n\n\n## 確認普通垃圾 (0)\n`

## Requirement Coverage
- 1（compute_pending_ids：保留順序、排除 done、去重保留首次）: compute_pending_ids
- 2（is_domain_scope_complete：`scan_complete is not True` 立即 False；含 `older_than:`/`newer_than:`/`before:`/`after:` 回 False；否則 True）: is_domain_scope_complete
- 3（classify_metadata_row：解析 from_addr/from_domain、is_old_2y、8 桶優先序 rough_bucket）: classify_metadata_row, _parse_from_addr, _bucket_a, _bucket_b, _rough_bucket
- 4（build_big_map_summary：MAP_ONLY、can_generate_cleanup_plan=False、scanned_total、target_total、complete、bucket_counts、year_counts、top_domains 各欄位；render_big_map_markdown：標題含 MAP_ONLY、進度統計、大分類表、Top 網域表含 2y+/⚠️/check 指令、年份熱區）: build_big_map_summary, _bucket_counts, _year_counts, _domain_stats, _top_domains, render_big_map_markdown, _render_top_domains_table
- 5（build_subscriptions_summary：僅 has_list_unsubscribe 為真、依 `(lower from_addr, unsubscribe_url)` 分組、依 `(-count, from_addr, unsubscribe_url)` 排序、六欄位輸出且 requires_check_before_auto_archive=True；render_subscriptions_markdown：SUBS.md 表格、標示須先 `zhiyimail check`、⚠️ 警示）: build_subscriptions_summary, _dual_prefix, render_subscriptions_markdown
- 6（render_rescue_markdown：依 message_id 排序、三區統計、救回明細含 `[SPAM]`/`[TRASH]` 來源標籤與 rule_id 並註明不自動加白名單、釣魚明細含 auth=fail 警示、SpamConfirmTrash 封數）: render_rescue_markdown, _render_rescue_items
