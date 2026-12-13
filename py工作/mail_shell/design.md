# mail_shell 設計書

## 函式（9 個）

### apply_delta_to_labels
- 拿到：`current_labels: list[str]`, `add_labels: list[str]`, `remove_labels: list[str]`
- 交出：`list[str]`
- 要做的事：將 `current_labels`、`remove_labels`、`add_labels` 轉為集合，先從 `set(current_labels)` 減去 `set(remove_labels)`，再與 `set(add_labels)` 取聯集，完整保留不在 `remove_labels` 內的其他使用者標籤（如 `STARRED`、`Tax-2025`），最後回傳依字典序排序且去重的字串清單 `sorted(...)`（重複套用具冪等性）。
- 例子：
  - `apply_delta_to_labels(["INBOX", "STARRED", "Tax-2025"], ["Zhiyi-ToDelete"], ["INBOX"])` -> `["STARRED", "Tax-2025", "Zhiyi-ToDelete"]`
  - `apply_delta_to_labels(["STARRED", "Zhiyi-ToDelete"], ["Zhiyi-ToDelete"], ["INBOX"])` -> `["STARRED", "Zhiyi-ToDelete"]`

### reverse_delta_to_labels
- 拿到：`current_labels: list[str]`, `add_labels: list[str]`, `remove_labels: list[str]`
- 交出：`list[str]`
- 要做的事：還原差量標籤操作：直接呼叫 `apply_delta_to_labels(current_labels, remove_labels, add_labels)`（即移除原先加入的 `add_labels`、補回原先移除的 `remove_labels`），完整保留使用者在清理後手動新增的星號或標籤（如 `STARRED`、`Tax-2025`），回傳依字典序排序且去重的字串清單（重複還原具冪等性）。
- 例子：
  - `reverse_delta_to_labels(["Zhiyi-ToDelete", "STARRED", "Tax-2025"], ["Zhiyi-ToDelete"], ["INBOX"])` -> `["INBOX", "STARRED", "Tax-2025"]`
  - `reverse_delta_to_labels(["INBOX", "STARRED"], ["Zhiyi-ToDelete"], ["INBOX"])` -> `["INBOX", "STARRED"]`

### make_wal_entry
- 拿到：`plan_hash: str`, `op: dict`
- 交出：`dict`
- 要做的事：建立單筆寫前日誌（WAL）字典，回傳 `{"plan_hash": str(plan_hash), "message_id": str(op.get("message_id", "")), "add_labels": list(op.get("add_labels", [])), "remove_labels": list(op.get("remove_labels", [])), "action": "apply"}`（複製清單避免外部參照被修改）。
- 例子：
  - `make_wal_entry("abc123", {"op_type": "delta_labels", "message_id": "m001", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"]})` -> `{"plan_hash": "abc123", "message_id": "m001", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"], "action": "apply"}`

### verify_plan_ready
- 拿到：`plan: dict`
- 交出：`bool`
- 要做的事：若 `not isinstance(plan, dict)` 回傳 `False`；取 `plan_hash = plan.get("plan_hash")` 與 `ops = plan.get("operations")`；以 `all([plan.get("status") == "READY", isinstance(plan_hash, str), bool(plan_hash), isinstance(ops, list)])` 驗證狀態與欄位型別，若為 `False` 回傳 `False`；否則呼叫 `json.dumps(ops, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` 編碼為 UTF-8 後以 `hashlib.sha256(...).hexdigest()` 計算預期雜湊值，回傳是否等於 `plan_hash`。
- 例子：
  - `verify_plan_ready({"status": "STAGED_ONLY", "plan_hash": "", "operations": []})` -> `False`
  - `verify_plan_ready({"status": "READY", "plan_hash": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945", "operations": []})` -> `True`

### apply_ops_to_mailbox
- 拿到：`mailbox: dict[str, list[str]]`, `plan_hash: str`, `ops: list[dict]`
- 交出：`dict`
- 要做的事：建立空清單 `wal_entries` 與 `skipped_ids`；依序巡覽 `ops`，取 `mid = str(op.get("message_id", ""))`；若 `mid not in mailbox`，將 `mid` 加入 `skipped_ids` 並略過；否則呼叫 `apply_delta_to_labels(mailbox[mid], op.get("add_labels", []), op.get("remove_labels", []))` 更新 `mailbox[mid]`，並將 `make_wal_entry(plan_hash, op)`（含 `plan_hash`、`message_id`、`add_labels`、`remove_labels`、`action`）附加至 `wal_entries`；最後回傳 `{"wal_entries": wal_entries, "skipped_ids": skipped_ids}`。
- 例子：
  - `apply_ops_to_mailbox({"m001": ["INBOX", "STARRED"]}, "h1", [{"message_id": "m001", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"]}, {"message_id": "m999", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"]}])` -> `{"wal_entries": [{"plan_hash": "h1", "message_id": "m001", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"], "action": "apply"}], "skipped_ids": ["m999"]}`

### execute_delta_plan
- 拿到：`mailbox: dict[str, list[str]]`, `plan: dict`, `dry_run: bool`
- 交出：`dict`
- 要做的事：Fail-Closed 閘門：先呼叫 `verify_plan_ready(plan)`，若為 `False` 則絕不修改 `mailbox`，立即回傳 `{"ok": False, "error": "invalid_or_unfinalized_plan", "applied": 0, "wal_entries": []}`；否則取 `plan_hash = plan["plan_hash"]` 與 `ops = plan["operations"]`；若 `dry_run` 為真，不修改 `mailbox`，將每筆 `op` 呼叫 `make_wal_entry(plan_hash, op)`（每筆含 `plan_hash`、`message_id`、`add_labels`、`remove_labels`、`action`）組成預覽清單 `preview`，回傳 `{"ok": True, "dry_run": True, "applied": len(preview), "wal_entries": preview}`；若 `dry_run` 為假，呼叫 `apply_ops_to_mailbox(mailbox, plan_hash, ops)` 取得 `res`，回傳 `{"ok": True, "dry_run": False, "applied": len(res["wal_entries"]), "wal_entries": res["wal_entries"], "skipped_ids": res["skipped_ids"]}`。
- 例子：
  - `execute_delta_plan({"m001": ["INBOX"]}, {"status": "STAGED_ONLY", "plan_hash": "", "operations": []}, False)` -> `{"ok": False, "error": "invalid_or_unfinalized_plan", "applied": 0, "wal_entries": []}`
  - `execute_delta_plan({"m001": ["INBOX"]}, ready_plan, True)` -> `{"ok": True, "dry_run": True, "applied": 1, "wal_entries": [{"plan_hash": "...", "message_id": "m001", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"], "action": "apply"}]}`
  - `execute_delta_plan({"m001": ["INBOX"]}, ready_plan, False)` -> `{"ok": True, "dry_run": False, "applied": 1, "wal_entries": [...], "skipped_ids": []}`

### rollback_from_wal
- 拿到：`mailbox: dict[str, list[str]]`, `wal_entries: list[dict]`
- 交出：`dict`
- 要做的事：初始化 `rolled_back = 0` 與空清單 `skipped_ids`；以 `reversed(wal_entries)` 逆序巡覽每筆紀錄 `entry`；若 `entry.get("action") != "apply"` 則略過；取 `mid = str(entry.get("message_id", ""))`；若 `mid not in mailbox`，將 `mid` 附加至 `skipped_ids` 並略過；否則呼叫 `reverse_delta_to_labels(mailbox[mid], entry.get("add_labels", []), entry.get("remove_labels", []))` 更新 `mailbox[mid]`（保留使用者事後新增的標籤與星號）並將 `rolled_back` 加 1；最後回傳 `{"ok": True, "rolled_back": rolled_back, "skipped_ids": skipped_ids}`。
- 例子：
  - `rollback_from_wal({"m001": ["Zhiyi-ToDelete", "STARRED"]}, [{"plan_hash": "h1", "message_id": "m001", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"], "action": "apply"}])` -> `{"ok": True, "rolled_back": 1, "skipped_ids": []}`
  - `rollback_from_wal({"m001": ["Zhiyi-ToDelete"]}, [{"message_id": "m999", "add_labels": ["Zhiyi-ToDelete"], "remove_labels": ["INBOX"], "action": "apply"}])` -> `{"ok": True, "rolled_back": 0, "skipped_ids": ["m999"]}`

### build_core_payload
- 拿到：`slices: list[list[dict]]`, `live_deltas: list[dict]`, `scan_complete: bool`, `min_age_days: int = 30`
- 交出：`dict`
- 要做的事：`min_age_days` 預設值為 `30`；將多片流式切片 `slices` 依序攤平為單一郵件清單 `emails = [email for sl in slices for email in sl]`；原樣複製並保留 `live_deltas` 內各筆增量紀錄（如 `message_id`、`thread_id`、`added_starred`）；回傳 `zhiyimail-core` 預期之 JSON 載荷字典：`{"rule_provenance": "zhiyimail.v1", "min_age_days": int(min_age_days), "scan_complete": bool(scan_complete), "unreadable_count": 0, "emails": emails, "live_deltas": list(live_deltas)}`。
- 例子：
  - `build_core_payload([[{"message_id": "m1"}], [{"message_id": "m2"}]], [{"message_id": "m1", "thread_id": "t1", "added_starred": True}], True, 30)` -> `{"rule_provenance": "zhiyimail.v1", "min_age_days": 30, "scan_complete": True, "unreadable_count": 0, "emails": [{"message_id": "m1"}, {"message_id": "m2"}], "live_deltas": [{"message_id": "m1", "thread_id": "t1", "added_starred": True}]}`

### invoke_rust_core
- 拿到：`core_bin: str`, `payload: dict`
- 交出：`dict`
- 要做的事：將 `payload` 以 `json.dumps(payload, ensure_ascii=False)` 序列化為 JSON 字串 `raw_in`，透過 `subprocess.run([core_bin], input=raw_in, text=True, capture_output=True, check=False)` 呼叫外部核心執行檔；若發生 `OSError`、或 `proc.returncode != 0`、或以 `json.loads(proc.stdout)` 解析時發生 `json.JSONDecodeError`、或解析結果不是 `dict` 型別，一律拋出 `RuntimeError`；成功時回傳解析後的字典（例如核心輸出含 `stage`、`evaluated` 等欄位之 JSON 物件）。
- 例子：
  - `invoke_rust_core("/bin/cat", {"stage": "Finalized", "evaluated": 2})` -> `{"stage": "Finalized", "evaluated": 2}`
  - `invoke_rust_core("/bin/false", {"stage": "Staged"})` -> 拋出 `RuntimeError`
  - `invoke_rust_core("/bin/true", {"stage": "Staged"})` -> 拋出 `RuntimeError`

## 要求對到哪個函式
- REQ-1：apply_delta_to_labels, reverse_delta_to_labels
- REQ-2：make_wal_entry, verify_plan_ready, apply_ops_to_mailbox, execute_delta_plan
- REQ-3：rollback_from_wal
- REQ-4：build_core_payload, invoke_rust_core
- REQ-5：apply_delta_to_labels, reverse_delta_to_labels, make_wal_entry, verify_plan_ready, apply_ops_to_mailbox, execute_delta_plan, rollback_from_wal, build_core_payload, invoke_rust_core
