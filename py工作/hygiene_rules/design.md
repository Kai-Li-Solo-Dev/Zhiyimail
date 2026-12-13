# hygiene_rules 設計書（v1.1）

## 函式（20 個）

### add_record_to_subcluster
- 拿到：`bucket: dict`, `rec: dict`
- 交出：`dict`
- 要做的事：建立 `bucket` 的淺拷貝（保留原鍵 `subcluster_id`、`category`、`from_domain`、`year`、`has_list_unsubscribe`）並複製 `sample_subjects` 與 `message_ids` 清單避免修改原輸入；將 `count` 加 1；依對照表 `{"Pass": "pass_count", "Block": "block_count", "Undecided": "undecided_count"}` 查詢 `rec.get("kind", "")`，若命中對應鍵則將該計數加 1；取 `subj = str(rec.get("subject", ""))`，若 `subj` 非空且尚未在 `sample_subjects` 中且 `len(sample_subjects) < 3` 則附加至 `sample_subjects`；將 `str(rec.get("message_id", ""))` 附加至 `message_ids` 並將 `message_ids` 依字典序排序；回傳更新後的小分類字典。
- 例子：
  - `add_record_to_subcluster(entry, {"message_id": "m2", "kind": "Pass", "subject": "Sale"})` -> 保留 `subcluster_id`、`category`、`from_domain`、`year`、`has_list_unsubscribe`，`count` 變 1、`pass_count` 變 1、`sample_subjects` 含 `"Sale"`、`message_ids` 為 `["m2"]`

### build_subclusters
- 拿到：`records: list[dict]`, `target_category: str`
- 交出：`list[dict]`
- 要做的事：建立空字典 `groups`；巡覽 `records`，取 `cat = str(rec.get("category", ""))`；若 `target_category` 非空字串且 `cat != target_category` 則略過；否則取 `domain = str(rec.get("from_domain", "")).lower()`、`year = int(rec.get("year", 0))`、`has_unsub = bool(rec.get("has_list_unsubscribe", False))`，以 `(cat, domain, year, has_unsub)` 為分組鍵；若鍵不在 `groups` 中則初始化分組字典 `{"subcluster_id": f"{cat}|{domain}|{year}|unsub={int(has_unsub)}", "category": cat, "from_domain": domain, "year": year, "has_list_unsubscribe": has_unsub, "count": 0, "pass_count": 0, "block_count": 0, "undecided_count": 0, "sample_subjects": [], "message_ids": []}`；再呼叫 `add_record_to_subcluster(groups[key], rec)` 更新該分組；最後將所有分組值轉成清單，依 `(-item["count"], item["from_domain"], item["year"], item["subcluster_id"])` 排序並回傳。
- 例子：
  - `build_subclusters([...], "promo_newsletter")` -> 僅保留 `promo_newsletter`，每組含 `pass_count`、`block_count`、`undecided_count`、`sample_subjects`、`message_ids`，依數量遞減、網域與年份遞增排序
  - `build_subclusters([...], "")` -> 保留所有大分類各自成組

### is_dual_purpose_sender
- 拿到：`sender: str`
- 交出：`bool`
- 要做的事：將 `sender` 轉為字串（若為 `None` 視為空字串）並執行 `.strip().lower()` 得 `s`；若 `"@"` 不在 `s` 中則回傳 `False`；取 `local = s.split("@", 1)[0]`；若 `local` 屬於通用通知前綴集合 `{"notice", "no-reply", "noreply", "service", "eservice", "info", "support", "automail"}` 則回傳 `True`，否則回傳 `False`。
- 例子：
  - `is_dual_purpose_sender("Notice@rutenmail.com.tw")` -> `True`
  - `is_dual_purpose_sender("no-reply@shop.com")` -> `True`
  - `is_dual_purpose_sender("deals@shop.com")` -> `False`
  - `is_dual_purpose_sender("rutenmail.com.tw")` -> `False`

### has_doc_attachment
- 拿到：`rec: dict`
- 交出：`bool`
- 要做的事：定義文件與壓縮副檔名集合 `doc_exts = {"pdf", "doc", "docx", "xls", "xlsx", "zip", "7z", "rar", "csv", "ics", "pem", "key"}`；合併 `rec.get("attachment_exts")`（若存在）與 `rec.get("attachments")`（若存在）成清單 `raw`；巡覽 `raw`，將每項轉為字串並取 `str(item).strip().lower().rsplit(".", 1)[-1]`（相容 `".PDF"`、`"pdf"` 與 `"contract.docx"`），若任一項落在 `doc_exts` 中則回傳 `True`，否則回傳 `False`（忽略 `.png`/`.jpg` 等內嵌圖片）。
- 例子：
  - `has_doc_attachment({"attachment_exts": [".PDF"]})` -> `True`
  - `has_doc_attachment({"attachments": ["report.xlsx"]})` -> `True`
  - `has_doc_attachment({"attachment_exts": ["png", "jpg"]})` -> `False`

### collect_blocked_domains
- 拿到：`domain_stats: list[dict] | None = None`
- 交出：`list[str]`
- 要做的事：`domain_stats` 預設值為 `None`；若 `not domain_stats` 則回傳 `[]`；建立空集合 `domains`；巡覽 `domain_stats`，取 `d = str(st.get("from_domain", "")).strip().lower()`；若 `all([bool(d), int(st.get("block_count", 0)) > 0])` 則將 `d` 加入 `domains`；回傳 `sorted(domains)`。
- 例子：
  - `collect_blocked_domains()` -> `[]`
  - `collect_blocked_domains([{"from_domain": "Bank.TW", "block_count": 2}, {"from_domain": "shop.com", "block_count": 0}])` -> `["bank.tw"]`

### collect_card_fields
- 拿到：`recs: list[dict]`
- 交出：`dict`
- 要做的事：初始化 `years = []`、`subjects = []`、`mids = set()`、`has_doc = False`；巡覽 `recs`：取 `y = int(rec.get("year", 0))`，若 `y > 0` 則附加至 `years`；以 `has_doc = any([has_doc, has_doc_attachment(rec)])` 更新是否有文件附件；取 `subj = str(rec.get("subject", ""))`，若 `all([bool(subj), subj not in subjects, len(subjects) < 3])` 則附加至 `subjects`；取 `mid = str(rec.get("message_id", ""))`，若 `mid` 非空則加入 `mids`；回傳字典 `{"years": years, "has_doc_attachment": has_doc, "sample_subjects": subjects, "message_ids": sorted(mids)}`。
- 例子：
  - `collect_card_fields([{"message_id": "m2", "year": 2025, "subject": "S1", "attachment_exts": [".pdf"]}, {"message_id": "m1", "year": 2021, "subject": "S2"}])` -> `{"years": [2025, 2021], "has_doc_attachment": True, "sample_subjects": ["S1", "S2"], "message_ids": ["m1", "m2"]}`

### build_decision_card
- 拿到：`index: int`, `category: str`, `sender: str`, `recs: list[dict]`, `blocked_domains: list[str]`
- 交出：`dict`
- 要做的事：定義層級對照表 `tier_map = {"SocialDigest": "TIER_1_BATCH_ARCHIVE", "HrMatchingDigest": "TIER_1_BATCH_ARCHIVE", "ContentNewsletter": "TIER_1_BATCH_ARCHIVE", "HrApplicantReply": "TIER_2_SEMANTIC_SPLIT", "SocialDm": "TIER_2_SEMANTIC_SPLIT", "FinanceRelatedNotice": "TIER_2_SEMANTIC_SPLIT"}`（其餘預設 `"TIER_3_KEEP_OR_INSPECT"`）；將 `sender` 正規化為 `s = str(sender).strip().lower()`；取 `domain = str(recs[0].get("from_domain", "")).strip().lower()`（若 `recs` 為空則 `""`），若 `all([not domain, "@" in s])` 則設 `domain = s.split("@", 1)[1]`；呼叫 `collect_card_fields(recs)` 取得 `fields`；取 `years = fields["years"]`，若 `years` 為空設 `span = ""`，否則若 `min(years) == max(years)` 設 `span = str(years[0])`，否則設 `span = f"{min(years)}-{max(years)}"`；計算 `dual = any([is_dual_purpose_sender(s), domain in blocked_domains])`；回傳字典：`{"card_id": f"CARD-{int(index):02d}", "category": str(category), "sender": s, "from_domain": domain, "count": len(recs), "year_span": span, "has_doc_attachment": fields["has_doc_attachment"], "dual_purpose_warning": dual, "review_tier": tier_map.get(str(category), "TIER_3_KEEP_OR_INSPECT"), "sample_subjects": fields["sample_subjects"], "message_ids": fields["message_ids"]}`。
- 例子：
  - `build_decision_card(1, "SocialDigest", "groupupdates@facebookmail.com", [{"message_id": "m1", "from_domain": "facebookmail.com", "year": 2021, "subject": "Post 1"}, {"message_id": "m2", "from_domain": "facebookmail.com", "year": 2025, "subject": "Post 2"}], [])` -> `card_id == "CARD-01"`, `year_span == "2021-2025"`, `review_tier == "TIER_1_BATCH_ARCHIVE"`

### build_decision_cards
- 拿到：`records: list[dict]`, `domain_stats: list[dict] | None = None`
- 交出：`list[dict]`
- 要做的事：`domain_stats` 預設值為 `None`；呼叫 `collect_blocked_domains(domain_stats)` 取得 `blocked`；建立空字典 `grouped`；巡覽 `records`，僅保留 `rec.get("kind") == "Undecided"` 的紀錄，其餘略過；取 `sender = str(rec.get("from_addr", "")).strip().lower()`，若為空則回退 `str(rec.get("from_domain", "")).strip().lower()`；依 `(str(rec.get("category", "")), sender)` 分組附加至 `grouped`；依層級排序表 `{"SocialDigest": 1, "HrMatchingDigest": 1, "ContentNewsletter": 1, "HrApplicantReply": 2, "SocialDm": 2, "FinanceRelatedNotice": 2}`（其餘為 `3`）將 `grouped.items()` 按 `(tier_rank, -len(recs), category, sender)` 排序；從 1 開始依序呼叫 `build_decision_card(idx, cat, sender, recs, blocked)` 配發 `CARD-01`、`CARD-02`...並回傳清單（每張決策卡必含 `card_id`、`category`、`sender`、`from_domain`、`count`、`year_span`、`has_doc_attachment`、`dual_purpose_warning`、`review_tier`、`sample_subjects`、`message_ids`）。
- 例子：
  - `build_decision_cards([...])` -> 省略 `domain_stats` 時預設為 `None`
  - `build_decision_cards([...], domain_stats)` -> 僅納入 `Undecided`，依 `(category, sender)` 分卡，按 `(tier_rank, -count, category, sender)` 排序並配發 `CARD-01`...

### is_clean_target_str
- 拿到：`url: str`
- 交出：`bool`
- 要做的事：檢查 `url` 必須為 `str` 型別且非空字串；逐字檢查每個字元 `ch` 皆須滿足 `ord(ch) > 32` 且 `ord(ch) != 127`（拒絕空白、換行、Tab 與任何控制字元）；全部符合回傳 `True`，否則回傳 `False`。
- 例子：
  - `is_clean_target_str("https://a.com/u")` -> `True`
  - `is_clean_target_str("https://a.com/\n")` -> `False`

### is_valid_host
- 拿到：`host: str`
- 交出：`bool`
- 要做的事：若 `host` 為空字串或包含 `"@"` 則回傳 `False`；將 `host` 以 `"."` 切割為 `parts`，僅當 `len(parts) >= 2` 且 `all(parts)`（所有標籤皆非空，排除前導點、尾點與連續點）時回傳 `True`，否則回傳 `False`。
- 例子：
  - `is_valid_host("mail.example.com")` -> `True`
  - `is_valid_host("localhost")` -> `False`
  - `is_valid_host(".example.com")` -> `False`

### validate_mailto_target
- 拿到：`rest: str`
- 交出：`bool`
- 要做的事：取 `addr = rest.split("?", 1)[0]` 去除查詢參數；若 `addr.count("@") != 1` 回傳 `False`；以 `"@"` 切割為 `local` 與 `domain`，僅當 `bool(local)` 為真且呼叫 `is_valid_host(domain)` 為 `True` 時回傳 `True`，否則回傳 `False`。
- 例子：
  - `validate_mailto_target("unsub@shop.example.com?subject=unsubscribe")` -> `True`
  - `validate_mailto_target("@shop.example.com")` -> `False`

### validate_unsubscribe_target
- 拿到：`url: str`
- 交出：`bool`
- 要做的事：先呼叫 `is_clean_target_str(url)`，若為 `False` 回傳 `False`；若 `url.startswith("https://")`，取 `url[8:]` 依序以 `"/"`、`"?"`、`"#"`、`":"` 做 `split(..., 1)[0]` 取得主機名稱 `host` 並回傳 `is_valid_host(host)`；若 `url.startswith("mailto:")`，回傳 `validate_mailto_target(url[7:])`；其餘協定（如 `http://`、`javascript:`、`data:`）一律回傳 `False`。
- 例子：
  - `validate_unsubscribe_target("https://promo.shop.com/unsub?id=1")` -> `True`
  - `validate_unsubscribe_target("mailto:unsub@shop.com")` -> `True`
  - `validate_unsubscribe_target("http://promo.shop.com/unsub")` -> `False`
  - `validate_unsubscribe_target("javascript:alert(1)")` -> `False`

### collect_unsubscribe_targets
- 拿到：`records: list[dict]`
- 交出：`list[dict]`
- 要做的事：建立空字典 `groups`；巡覽 `records`，取 `url = rec.get("unsubscribe_url", "")` 與 `meta = (rec.get("kind"), rec.get("channel"), bool(rec.get("in_spam", False)), rec.get("auth_status"))`；若 `meta != ("Pass", "PromoMarketing", False, "pass")` 或呼叫 `validate_unsubscribe_target(url)` 為 `False` 則略過；否則取 `domain = str(rec.get("from_domain", "")).lower()`，以 `(domain, url)` 透過 `setdefault` 建立或取得分組 `{"from_domain": domain, "unsubscribe_url": url, "message_count": 0, "sample_message_ids": []}`，將 `message_count` 加 1；取 `mid = str(rec.get("message_id", ""))`，若 `mid` 不在 `sample_message_ids` 中則將 `sample_message_ids` 更新為 `(sample_message_ids + [mid])[:5]`；最後將所有分組值依 `(-item["message_count"], item["from_domain"], item["unsubscribe_url"])` 排序回傳。
- 例子：
  - `collect_unsubscribe_targets([...])` -> 排除 `in_spam=True`、`auth_status!="pass"`、非 `PromoMarketing` 與非法 URL，並依 `(from_domain, unsubscribe_url)` 彙整計數

### collect_generic_sender_domains
- 拿到：`records: list[dict] | None = None`
- 交出：`list[str]`
- 要做的事：`records` 預設值為 `None`；若 `not records` 則回傳 `[]`；建立空集合 `domains`；巡覽 `records`，取 `sender = str(rec.get("from_addr", "")).strip().lower()`；僅當 `all([rec.get("kind") == "Pass", is_dual_purpose_sender(sender)])` 為真時，取 `d = str(rec.get("from_domain", "")).strip().lower()`，將 `d if d else sender.split("@", 1)[1]` 加入 `domains`；回傳 `sorted(domains)`，用於禁止通用通知前綴帳號所屬網域進入 `auto_archive_domain_filters`。
- 例子：
  - `collect_generic_sender_domains()` -> `[]`
  - `collect_generic_sender_domains([{"kind": "Pass", "from_addr": "notice@rutenmail.com.tw", "from_domain": "rutenmail.com.tw"}])` -> `["rutenmail.com.tw"]`

### collect_auto_archive_filters
- 拿到：`stage: str`, `scan_complete: bool`, `domain_stats: list[dict]`, `min_pass_count: int`, `records: list[dict] | None = None`
- 交出：`list[dict]`
- 要做的事：`records` 預設值為 `None`；Fail-Closed 封口閘門：若 `stage != "Finalized"` 或 `scan_complete is not True`，立即回傳空清單 `[]`；定義共享寄件網域集合 `shared = {"gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me", "protonmail.com", "substack.com", "sendgrid.net", "mailchimp.com", "amazonses.com", "mailgun.org", "postmarkapp.com", "constantcontact.com"}`；呼叫 `collect_generic_sender_domains(records)` 轉成集合 `generic`；巡覽 `domain_stats`，取 `domain = str(st.get("from_domain", "")).lower()`，以 `all([bool(domain), domain not in shared, domain not in generic, st.get("block_count") == 0, st.get("undecided_count") == 0, st.get("in_spam") == 0, st.get("auth_all_pass") is True, "pass_count" in st, st.get("pass_count", -1) >= min_pass_count])` 嚴格 Fail-Closed 篩選（任一必備鍵缺失或屬於通用通知前綴帳號網域皆排除，即使該網域 0 `BLOCK` / 0 `UNDECIDED` 亦降級不進自動歸檔），符合者產出 `{"from_domain": domain, "pass_count": int(st["pass_count"]), "block_count": 0, "undecided_count": 0}`；依 `(-item["pass_count"], item["from_domain"])` 排序回傳。
- 例子：
  - `collect_auto_archive_filters("Staged", True, [...], 2)` -> `[]`
  - `collect_auto_archive_filters("Finalized", False, [...], 2)` -> `[]`
  - `collect_auto_archive_filters("Finalized", True, [{"from_domain": "rutenmail.com.tw", "pass_count": 5, "block_count": 0, "undecided_count": 0, "in_spam": 0, "auth_all_pass": True}], 2, [{"kind": "Pass", "from_addr": "notice@rutenmail.com.tw", "from_domain": "rutenmail.com.tw"}])` -> `[]`

### build_hygiene_recommendations
- 拿到：`stage: str`, `scan_complete: bool`, `records: list[dict]`, `domain_stats: list[dict]`, `min_pass_count: int = 2`
- 交出：`dict`
- 要做的事：`min_pass_count` 預設值為 `2`；呼叫 `collect_unsubscribe_targets(records)` 取得 `unsubscribe_targets`（每項含 `from_domain`、`unsubscribe_url`、`message_count`、`sample_message_ids`，通用通知帳號仍可出現在單筆退訂）；呼叫 `collect_auto_archive_filters(stage, scan_complete, domain_stats, min_pass_count, records)` 取得 `auto_archive_domain_filters`（每項含 `from_domain`、`pass_count`、`block_count`、`undecided_count`，自動排除通用通知帳號所屬網域）；從 `records` 篩選 `rec.get("spam_rescue_review") is True` 者建立 `spam_rescue_candidates`，每筆轉換為 `{"message_id": str(rec.get("message_id", "")), "from_addr": str(rec.get("from_addr", "")), "from_domain": str(rec.get("from_domain", "")).lower(), "subject": str(rec.get("subject", "")), "auth_status": str(rec.get("auth_status", "")), "rule_id": str(rec.get("rule_id", "")), "matched_context": str(rec.get("matched_context", "")), "auto_allowlist": False}`（`auto_allowlist` 固定為 `False`），依 `message_id` 排序；回傳字典 `{"unsubscribe_targets": ..., "auto_archive_domain_filters": ..., "spam_rescue_candidates": ...}`。
- 例子：
  - `build_hygiene_recommendations("Staged", False, records, stats)` -> 省略 `min_pass_count` 時預設為 `2`，且 `auto_archive_domain_filters` 必為 `[]`
  - `build_hygiene_recommendations("Finalized", True, [{"kind": "Pass", "channel": "PromoMarketing", "in_spam": False, "auth_status": "pass", "from_addr": "notice@rutenmail.com.tw", "from_domain": "rutenmail.com.tw", "unsubscribe_url": "https://rutenmail.com.tw/u", "message_id": "m1"}], [{"from_domain": "rutenmail.com.tw", "pass_count": 3, "block_count": 0, "undecided_count": 0, "in_spam": 0, "auth_all_pass": True}], 2)` -> `unsubscribe_targets` 保留該單筆退訂，但 `auto_archive_domain_filters` 必排除 `rutenmail.com.tw`

### compute_plan_hash
- 拿到：`operations: list[dict]`
- 交出：`str`
- 要做的事：呼叫 `json.dumps(operations, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` 產生確定性 JSON 字串，以 UTF-8 編碼後呼叫 `hashlib.sha256(...).hexdigest()` 回傳小寫十六進位 SHA-256 摘要字串。
- 例子：
  - `compute_plan_hash([])` -> `"4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"`

### record_to_delta_op
- 拿到：`rec: dict`, `approved_ids: list[str]`
- 交出：`dict | None`
- 要做的事：取 `kind = rec.get("kind", "")` 與 `mid = str(rec.get("message_id", ""))`；**零 `BLOCK` 重疊不變量**：若 `kind == "Block"` 立即回傳 `None`（絕不允許 `approved_ids` 覆寫 `Block`）；若 `mid` 為空字串回傳 `None`；若 `kind != "Pass"` 且 `mid not in approved_ids` 回傳 `None`；以對照表 `{"SpamConfirmTrash": (["Zhiyi-SpamTrash"], ["SPAM"])}.get(rec.get("channel"), (["Zhiyi-ToDelete"], ["INBOX"]))` 取得 `(add_labels, remove_labels)`，回傳 `{"op_type": "delta_labels", "message_id": mid, "add_labels": add_labels, "remove_labels": remove_labels}`（僅差量標籤操作，絕不整組覆寫標籤或永久刪除）。
- 例子：
  - `record_to_delta_op({"message_id": "m1", "kind": "Block", "channel": "Inbox"}, ["m1"])` -> `None`
  - `record_to_delta_op({"message_id": "m2", "kind": "Pass", "channel": "SpamConfirmTrash"}, [])` -> `{"op_type": "delta_labels", "message_id": "m2", "add_labels": ["Zhiyi-SpamTrash"], "remove_labels": ["SPAM"]}`

### build_cleanup_plan
- 拿到：`stage: str`, `scan_complete: bool`, `records: list[dict]`, `approved_ids: list[str]`
- 交出：`dict`
- 要做的事：Fail-Closed 封口閘門：若 `stage != "Finalized"` 或 `scan_complete is not True`，立即回傳 `{"status": "STAGED_ONLY", "plan_hash": "", "operation_count": 0, "operations": []}`；否則建立空字典 `ops_by_id`，巡覽 `records` 逐筆呼叫 `record_to_delta_op(rec, approved_ids)`（強制執行零 `BLOCK` 重疊不變量：任何 `kind == "Block"` 紀錄即使誤含於 `approved_ids` 亦必排除，絕不產出操作；每筆合格操作含 `op_type`、`message_id`、`add_labels`、`remove_labels`），若結果非 `None` 則用 `ops_by_id.setdefault(op["message_id"], op)` 去重保留第一筆；將 `ops_by_id.values()` 依 `message_id` 字典序排序得到 `operations`；呼叫 `compute_plan_hash(operations)` 計算 `plan_hash`；回傳 `{"status": "READY", "plan_hash": plan_hash, "operation_count": len(operations), "operations": operations}`。
- 例子：
  - `build_cleanup_plan("Staged", True, records, [])` -> `{"status": "STAGED_ONLY", "plan_hash": "", "operation_count": 0, "operations": []}`
  - `build_cleanup_plan("Finalized", True, records, ["m_block", "m_undecided"])` -> `status == "READY"`，排除 `m_block`（零 `BLOCK` 重疊不變量），僅納入合格 `Pass` 與 `m_undecided` 並附 `plan_hash`

### verify_plan_hash
- 拿到：`plan: dict`
- 交出：`bool`
- 要做的事：若 `not isinstance(plan, dict)` 回傳 `False`；取 `plan_hash = plan.get("plan_hash")` 與 `ops = plan.get("operations")`；以 `all([plan.get("status") == "READY", isinstance(plan_hash, str), bool(plan_hash), isinstance(ops, list)])` 驗證結構與狀態，若為 `False` 回傳 `False`；否則呼叫 `compute_plan_hash(ops)` 比對是否等於 `plan_hash` 並回傳布林值。
- 例子：
  - `verify_plan_hash({"status": "STAGED_ONLY", "plan_hash": "", "operation_count": 0, "operations": []})` -> `False`
  - `verify_plan_hash({"status": "READY", "plan_hash": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945", "operation_count": 0, "operations": []})` -> `True`

## 要求對到哪個函式
- REQ-1：add_record_to_subcluster, build_subclusters
- REQ-2：is_dual_purpose_sender, has_doc_attachment, collect_blocked_domains, collect_card_fields, build_decision_card, build_decision_cards
- REQ-3：is_clean_target_str, is_valid_host, validate_mailto_target, validate_unsubscribe_target
- REQ-4：collect_unsubscribe_targets, collect_generic_sender_domains, collect_auto_archive_filters, build_hygiene_recommendations
- REQ-5：compute_plan_hash, record_to_delta_op, build_cleanup_plan, verify_plan_hash
- REQ-6：add_record_to_subcluster, build_subclusters, is_dual_purpose_sender, has_doc_attachment, collect_blocked_domains, collect_card_fields, build_decision_card, build_decision_cards, is_clean_target_str, is_valid_host, validate_mailto_target, validate_unsubscribe_target, collect_unsubscribe_targets, collect_generic_sender_domains, collect_auto_archive_filters, build_hygiene_recommendations, compute_plan_hash, record_to_delta_op, build_cleanup_plan, verify_plan_hash
