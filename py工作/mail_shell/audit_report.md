# mail_shell 獨立唯讀稽核報告（KP2b Cold Auditor）

- **稽核對象**：Unit 4 `mail_shell`（Python，薄 I/O 與差量冪等回寫外殼）
- **檢視範圍**：`結構圖.md`、`spec.md`、`import.txt`、`design.md`，全部 9 組 `prompt_*.txt` 與 `cases_*.json`（共 29 筆測試案例），並交叉核對 `py工作/hygiene_rules/hygiene_rules.py` 與 `src/main.rs` 介面契約
- **稽核立場**：零前置脈絡、嚴格唯讀、Fail-Closed 導向

---

## 1. 規格與 Fail-Closed 忠實度檢核

### 1.1 差量標籤運算與冪等還原（`apply_delta_to_labels`、`reverse_delta_to_labels`）
- **通過**：`apply_delta_to_labels` 以 `(set(current_labels) - set(remove_labels)) | set(add_labels)` 運算並回傳 `sorted(...)`，僅增減指定標籤、絕不整組覆寫，完整保留使用者既有或期間新增的 `STARRED`、`Tax-2025` 等標籤；重複套用具冪等性且自動去重排序。
- **通過**：`reverse_delta_to_labels` 直接委派 `apply_delta_to_labels(current_labels, remove_labels, add_labels)`，僅移除原加入標籤並補回原移除標籤，完整保留清理後使用者手動新增之標籤與星號；重複還原具冪等性。
- **測試覆蓋**：`cases_apply_delta_to_labels.json`（4 筆）與 `cases_reverse_delta_to_labels.json`（3 筆）均涵蓋 `STARRED`/`Tax-2025` 保留、重複套用／重複還原冪等性，以及 `SPAM` 獨立通道差量移動與還原。

### 1.2 `verify_plan_ready` 與 `hygiene_rules` SHA-256 契約一致性
- **通過**：與 `py工作/hygiene_rules/hygiene_rules.py` 的 `compute_plan_hash` / `verify_plan_hash` 逐行比對完全一致：
  - 先檢核 `isinstance(plan, dict)`，再以 `all([plan.get("status") == "READY", isinstance(plan_hash, str), bool(plan_hash), isinstance(ops, list)])` 嚴格把關狀態與欄位型別。
  - 以 `json.dumps(ops, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` 編碼 UTF-8 後計算 `hashlib.sha256(...).hexdigest()` 比對 `plan_hash`。
- **獨立驗算**：已以獨立腳本重新計算 `cases_verify_plan_ready.json`、`cases_execute_delta_plan.json` 與 `cases_apply_ops_to_mailbox.json` 內全部 SHA-256 雜湊值，與 `hygiene_rules.compute_plan_hash` **100% 吻合**。

### 1.3 `execute_delta_plan`（含 `make_wal_entry`、`apply_ops_to_mailbox`）Fail-Closed 閘門
- **通過（阻擋未封口與竄改計畫）**：最先呼叫 `verify_plan_ready(plan)`；遇 `STAGED_ONLY`、空雜湊或竄改 `plan_hash` 時立即回傳 `{"ok": False, "error": "invalid_or_unfinalized_plan", "applied": 0, "wal_entries": []}`，絕不修改 `mailbox`。
- **通過（`dry_run=True` 零副作用預覽）**：驗證通過且 `dry_run` 為真時，不修改 `mailbox`，僅對每筆 `op` 以 `make_wal_entry` 產生預覽 WAL 清單並回傳 `{"ok": True, "dry_run": True, "applied": len(preview), "wal_entries": preview}`。
- **通過（正式套用與缺件跳過）**：`dry_run=False` 時委派 `apply_ops_to_mailbox` 逐筆差量更新存在的 `message_id` 並寫入 `action: "apply"` 之 WAL 紀錄（複製清單避免外部參照汙染），不存在之 `message_id` 安全跳過並記錄於 `skipped_ids`。

### 1.4 `rollback_from_wal` 逆序差量還原
- **通過**：以 `reversed(wal_entries)` 逆序巡覽，僅處理 `entry.get("action") == "apply"` 之紀錄（忽略如 `"preview"` 等非套用紀錄），找不到 `message_id` 時安全跳過並加入 `skipped_ids`，否則呼叫 `reverse_delta_to_labels` 還原並累加 `rolled_back`，回傳 `{"ok": True, "rolled_back": rolled_back, "skipped_ids": skipped_ids}`。

### 1.5 `build_core_payload` 與 `invoke_rust_core` 對齊 `zhiyimail-core` JSON 介面
- **通過（輸入 Schema 一致）**：已逐欄位核對 `src/main.rs`（第 563–670 行），`build_core_payload` 輸出的 6 個欄位（`rule_provenance: "zhiyimail.v1"`、`min_age_days`、`scan_complete`、`unreadable_count: 0`、`emails`、`live_deltas`）與 `zhiyimail-core` 解析邏輯完全相符；`src/main.rs` 於未提供 `total_input` 時自動採用 `email_inputs.len() + unreadable_count`，滿足 `core_verdict::check_pre_gates` 的封閉覆蓋率預檢。
- **通過（錯誤防護）**：`invoke_rust_core` 以 `subprocess.run([core_bin], input=raw_in, text=True, capture_output=True, check=False)` 呼叫外部二進位檔，對 `OSError`、非零結束碼、`json.JSONDecodeError` 及非 `dict` 輸出皆明確拋出 `RuntimeError`。

---

## 2. 盲寫建置者（Blind Code Builder）一致性檢核

- **契約對齊**：全部 9 份 `prompt_*.txt` 與 `design.md` 及 `cases_*.json` 的函式名、參數順序、回傳欄位鍵名、錯誤型別與邊界條件完全一致，無隱藏假設。
- **上游依賴與匯入**：`import.txt` 僅含 `hashlib`、`json`、`subprocess`（皆為純標準函式庫且全數使用）；有相依函式之 prompt（`reverse_delta_to_labels`、`apply_ops_to_mailbox`、`execute_delta_plan`、`rollback_from_wal`）皆於 `terms["upstream"]` 完整列出正確簽章。
- **記憶體模擬驗證**：依 9 份 `prompt_*.txt` 在記憶體中盲寫實作（未寫入任何原始碼檔）並執行全部 9 份 `cases_*.json`，結果為 **29 / 29 全數通過**。

---

## 3. Python 簡單度上限可行性檢核（`CC <= 6`, `Depth <= 3`, `Lines <= 25`）

以下為依 9 份 `prompt_*.txt` 直接實作後之靜態 AST 指標量測結果，全數函式均穩健落於 Zhiyi 嚴格上限內：

| 函式名稱 | CC（上限 6） | 最大巢狀深度（上限 3） | 非空行數（上限 25） | 判定 |
| --- | :---: | :---: | :---: | :---: |
| `apply_delta_to_labels` | 1 | 0 | 3 | PASS |
| `reverse_delta_to_labels` | 1 | 0 | 2 | PASS |
| `make_wal_entry` | 1 | 0 | 8 | PASS |
| `verify_plan_ready` | 3 | 1 | 15 | PASS |
| `apply_ops_to_mailbox` | 3 | 2 | 13 | PASS |
| `execute_delta_plan` | 4 | 1 | 21 | PASS |
| `rollback_from_wal` | 4 | 2 | 15 | PASS |
| `build_core_payload` | 3 | 0 | 10 | PASS |
| `invoke_rust_core` | 5 | 1 | 17 | PASS |

---

## 4. 非阻斷性建議（Advisory Notes）

以下 4 點不影響本單元 9 個函式的設計正確性與 29 筆單元測試，建議於整合驗收或後續加固時留意：

1. **整合層串接 `run_slice_pipeline` 與 CLI**：`spec.md` 第 4 項提及 `run_slice_pipeline` 與 CLI 入口，本單元設計將其拆為無跨單元依賴的 `build_core_payload` 與 `invoke_rust_core`（保持 `import.txt` 純 stdlib）；進入最終整合層（如薄 CLI 腳本）時，須補齊 `build_core_payload -> invoke_rust_core -> hygiene_rules -> execute_delta_plan / rollback_from_wal` 的端對端串接。
2. **`rollback_from_wal` 逆序性與 `mailbox` 副作用驗證**：現行 `cases_*.json` 僅比對回傳值，且 `cases_rollback_from_wal.json` 僅含單一遺失 ID（`m999`），無法單靠回傳值區分正向或逆序巡覽，亦未直接斷言 `mailbox` 在 `STAGED_ONLY` / `dry_run=True` 下未被修改、以及 `apply` / `rollback` 後標籤確實保留 `STARRED`。建議於整合驗收測試補齊 `mailbox` 狀態與逆序（如多筆遺失 ID 或同信件連續操作）斷言。
3. **`prompt_build_core_payload.txt` 預設參數標記**：`task["def"]` 寫為 `def build_core_payload(slices, live_deltas, scan_complete, min_age_days)` 未帶 `=30`，但 `gets` 與 `must_do` 第一條已明定 `min_age_days` 預設值為 `30`，且測試均顯式傳入 4 個參數；盲寫建置者依 `must_do` 補上 `min_age_days=30` 即可。
4. **`cases_verify_plan_ready.json` 非 dict 案例**：第 5 筆案例名稱為 `rejects_non_dict_or_empty_hash`，實際輸入為空 `plan_hash` 之 dict；若需更完整覆蓋型別防呆，可於整合測試額外驗證傳入 `None` 或 `list` 時回傳 `False`。

---

VERDICT: PASS
