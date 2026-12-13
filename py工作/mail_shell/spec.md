# mail_shell 規格書

## 原話與終點
對應 `結構圖.md` 單元 4：`mail_shell`（語言：python｜依賴：`core_verdict`, `mail_triage`, `hygiene_rules`）。
薄 I/O 與差量冪等回寫外殼，負責流式切片管理、呼叫編譯後的 Rust 核心執行檔 `zhiyimail-core`、串接 `hygiene_rules` 產出小分類與分離式收信建議，並執行強制驗證 `plan_hash` 與 `Finalized` 狀態的 `--dry-run` / 差量回寫（含寫前日誌 WAL `rollback_log.jsonl`）與一鍵差量還原。

## 範圍與邊界
- **範圍內**：純 Python 標準函式庫（`json`, `pathlib`, `subprocess`, `argparse`, `datetime` 等），薄協調與檔案／模擬信箱 I/O、WAL 紀錄與冪等差量標籤加減。
- **範圍外**：絕不在此重複撰寫核心判定邏輯（全權交給 `zhiyimail-core`）或規則篩選邏輯（全權交給 `hygiene_rules`）；絕不執行整組標籤覆寫或永久刪除 API。

## 要求
1. **差量標籤運算（純函式，`apply_delta_to_labels` 與 `reverse_delta_to_labels`）**：
   - `apply_delta_to_labels(current_labels: list[str], add_labels: list[str], remove_labels: list[str]) -> list[str]`：
     - 僅移除 `remove_labels` 內指定的標籤、並加入尚未存在的 `add_labels`，**完整保留使用者期間手動新增的其他標籤（例如 `STARRED`、`Tax-2025`）**；回傳去重排序後的清單，重複套用具冪等性。
   - `reverse_delta_to_labels(current_labels: list[str], add_labels: list[str], remove_labels: list[str]) -> list[str]`：
     - 還原時僅移除原先加入的 `add_labels`、補回原先移除的 `remove_labels`，**絕不覆蓋使用者在清理後手動新增的新標籤或星號**；回傳去重排序後的清單，重複還原具冪等性。

2. **差量回寫計畫執行與 WAL（`execute_delta_plan`）**：
   - 接收 `mailbox: dict[str, list[str]]`（`message_id -> labels`）、`plan: dict`、`dry_run: bool`、`verify_fn`（由呼叫端傳入 `verify_plan_hash`，或於函式內透過 `hygiene_rules.verify_plan_hash` 驗證）。
   - **Fail-Closed 閘門**：若 `plan.get("status") != "READY"` 或 `plan_hash` 驗章失敗，必回傳 `{"ok": False, "error": "invalid_or_unfinalized_plan", "applied": 0, "wal_entries": []}`，絕不修改 `mailbox`。
   - 若 `dry_run` 為 `True`，不修改 `mailbox`，回傳 `{"ok": True, "dry_run": True, "applied": len(ops), "wal_entries": [...]}`（預覽將執行的差量操作）。
   - 若 `dry_run` 為 `False`，逐筆對 `mailbox` 套用 `apply_delta_to_labels`，並為每筆實際套用的操作產出一筆 WAL 紀錄 `{"plan_hash", "message_id", "add_labels", "remove_labels", "action": "apply"}`；若找不到該 `message_id` 則安全跳過並記錄於 `skipped_ids`。

3. **一鍵差量還原（`rollback_from_wal`）**：
   - 接收 `mailbox: dict[str, list[str]]` 與 `wal_entries: list[dict]`。
   - 逆序套用 `reverse_delta_to_labels` 至 `mailbox`（僅還原 `action == "apply"` 之紀錄，保留使用者期間新增標籤），回傳 `{"ok": True, "rolled_back": count, "skipped_ids": [...]}`。

4. **Rust 核心橋接呼叫與 CLI 入口（`invoke_rust_core`, `run_slice_pipeline`）**：
   - `invoke_rust_core(core_bin: str, payload: dict) -> dict`：透過 `subprocess.run` 將 JSON 寫入 `stdin` 並解析 `stdout` JSON；非零結束碼或非法 JSON 時拋出明確 `RuntimeError`。
   - `run_slice_pipeline(core_bin: str, slices: list[list[dict]], live_deltas: list[dict], scan_complete: bool, min_age_days: int = 30)`：呼叫 Rust 核心進行正規化、逐信判定與跨片對帳封口，並銜接 `hygiene_rules` 產出小分類、分離式收信建議與清理計畫。

5. **實作與簡單度限制**：
   - 純 Python 3.11 標準函式庫。
   - 每個函式須滿足 Zhiyi Python 簡單度上限：`CC <= 6`、最大巢狀深度 `<= 3`、非空行數 `<= 25`。
