VERDICT: PASS

# hygiene_rules v1.1 獨立冷稽核報告（Cold Auditor — Round 2）

- **稽核對象**：Unit 3 `hygiene_rules` v1.1（Python，純邏輯零 I/O，共 20 個函式）
- **檢視範圍**：`結構圖.md`、`spec.md`、`design.md`、`import.txt`，以及全部 20 組 `prompt_*.txt` 與 `cases_*.json`（共 84 題）
- **稽核立場**：獨立唯讀、Fail-Closed 導向（僅更新本報告，未修改任何規格、設計、測試案例或產品碼）

---

## 1. Round 1 阻斷項修復覆核（4 / 4 全數關閉）

| 編號 | Round 1 阻斷項 | Round 2 修復內容 | 覆核結果 |
| --- | --- | --- | :---: |
| BLOCK-1 | `collect_auto_archive_filters` 超出 `CC <= 6`（CC=8～10） | 拆出 `collect_generic_sender_domains(records=None)`（CC=5, Depth=2, Lines=10）；`collect_auto_archive_filters` 降至 **CC=5, Depth=2, Lines=15** | **已關閉** |
| BLOCK-2 | `build_decision_cards` 超出 `CC <= 6`（CC=7～9） | 拆出 `collect_blocked_domains(domain_stats=None)`（CC=4, Depth=2, Lines=9）；`build_decision_cards` 降至 **CC=5, Depth=2, Lines=16** | **已關閉** |
| BLOCK-3 | `build_decision_card` 自然實作超標（CC=10, Lines=28） | 拆出 `collect_card_fields(recs)`（CC=5, Depth=2, Lines=19），並補上 `sender` 大小寫正規化；`build_decision_card` 降至 **CC=5, Depth=1, Lines=21～23** | **已關閉** |
| BLOCK-4 | `prompt_*.txt` 預設參數契約缺漏 | 5 個含預設參數之函式（`collect_blocked_domains`、`build_decision_cards`、`collect_generic_sender_domains`、`collect_auto_archive_filters`、`build_hygiene_recommendations`）之 `task["def"]`、`gets`、`must_do` 與 `terms["upstream"]` 均已完全對齊預設值 | **已關閉** |

另確認 Architect 為維持 20 函式總數所做之三處內聯重構（`make_subcluster_entry` 併入 `build_subclusters`、`format_year_span` 併入 `build_decision_card`、`collect_spam_rescue_candidates` 併入 `build_hygiene_recommendations`），三者均未突破任何複雜度或行數上限，亦無功能退化。

---

## 2. v1.1 規格忠實度檢核（對齊 `spec.md` 與 `結構圖.md`）

### 2.1 `build_decision_cards`（含 `is_dual_purpose_sender`、`has_doc_attachment`、`collect_blocked_domains`、`collect_card_fields`、`build_decision_card`）
- **PASS**：僅納入 `kind == "Undecided"`，依 `(category, sender)` 分卡；三層 `review_tier`（`TIER_1_BATCH_ARCHIVE` / `TIER_2_SEMANTIC_SPLIT` / `TIER_3_KEEP_OR_INSPECT`）、8 個通用通知前綴與 `block_count > 0` 雙重 `dual_purpose_warning`、12 種文件／壓縮副檔名判定、`(tier_rank, -count, category, sender)` 排序、`CARD-01`.. 編號、`year_span` 格式、前 3 筆不重複主旨與排序後 `message_ids` 均與 `spec.md` v1.1 完全一致。

### 2.2 `collect_auto_archive_filters` 通用通知前綴防護（含 `collect_generic_sender_domains`、`build_hygiene_recommendations`）
- **PASS**：Fail-Closed 封口閘門、缺鍵拒絕、15 個共享寄件網域排除與 8 個通用通知前綴 `Pass` 紀錄網域排除均完整落實；通用通知帳號降級保留於 `unsubscribe_targets`、排除於 `auto_archive_domain_filters`；`spam_rescue_candidates` 固定輸出 `auto_allowlist: False` 並依 `message_id` 排序。

### 2.3 `build_cleanup_plan` 零 `BLOCK` 重疊不變量（含 `record_to_delta_op`、`compute_plan_hash`、`verify_plan_hash`）
- **PASS**：未封口強制回傳 `STAGED_ONLY`；`record_to_delta_op` 優先攔截 `kind == "Block"`，即使誤入 `approved_ids` 亦絕對排除；僅輸出 `delta_labels` 差量標籤，去重排序並通過全部 SHA-256 `plan_hash` 驗算。

---

## 3. Blind Builder 一次通過 84 題檢核

- **契約一致性**：全部 20 份 `prompt_*.txt` 之 `task["def"]`、`gets`、`must_do` 與 `terms["upstream"]` 零衝突、無預設參數落差，所有欄位名、排序規則與 `card_id` 格式均明確可推導。
- **盲寫模擬驗證**：僅依 20 份 `prompt_*.txt`（不看 `cases_*.json`）於記憶體中以自然直覺寫法實作並執行全數 20 份測試檔，結果為 **84 / 84 通過**；額外驗證 5 個函式省略選用參數之呼叫亦全數通過。

---

## 4. 全 20 函式 Python 簡單度上限量測（`CC <= 6`, `Depth <= 3`, `Lines <= 25`）

以下為自然盲寫實作之標準 AST McCabe 複雜度、最大巢狀深度與非空行數實測結果：

| 函式名稱 | CC（上限 6） | 最大巢狀深度（上限 3） | 非空行數（上限 25） | 判定 |
| --- | :---: | :---: | :---: | :---: |
| `add_record_to_subcluster` | 3 | 1 | 15 | PASS |
| `build_subclusters` | 4 | 2 | 22 | PASS |
| `is_dual_purpose_sender` | 3 | 1 | 6 | PASS |
| `has_doc_attachment` | 4 | 2 | 8 | PASS |
| `collect_blocked_domains` | 4 | 2 | 9 | PASS |
| `collect_card_fields` | 5 | 2 | 19 | PASS |
| `build_decision_card` | 5 | 1 | 21–23 | PASS |
| `build_decision_cards` | 5 | 2 | 16 | PASS |
| `is_clean_target_str` | 5 | 1 | 6 | PASS |
| `is_valid_host` | 4 | 1 | 5 | PASS |
| `validate_mailto_target` | 3 | 1 | 6 | PASS |
| `validate_unsubscribe_target` | 4 | 1 | 9 | PASS |
| `collect_unsubscribe_targets` | 5 | 2 | 14 | PASS |
| `collect_generic_sender_domains` | 5 | 2 | 10 | PASS |
| `collect_auto_archive_filters` | 5 | 2 | 15 | PASS |
| `build_hygiene_recommendations` | 3 | 2 | 20 | PASS |
| `compute_plan_hash` | 1 | 0 | 3 | PASS |
| `record_to_delta_op` | 5 | 1 | 13 | PASS |
| `build_cleanup_plan` | 5 | 2 | 15 | PASS |
| `verify_plan_hash` | 3 | 1 | 8 | PASS |

全部 20 個函式均穩定落於 `CC <= 5`、`Depth <= 2`、`Lines <= 23`，安全餘裕充足。

---

## 5. 非阻斷性備註（Advisory Notes）

1. `prompt_build_decision_card.txt` 與 `prompt_build_decision_cards.txt` 的 `terms["upstream"]` 仍列出間接相依之 `def has_doc_attachment(rec)`（由 `collect_card_fields` 呼叫），屬無害冗餘資訊，不影響建置或測試。
2. `結構圖.md` 第 78 行口語標記為 `domain`，而 `spec.md` 第 29 行、`design.md` 與全部測試檔均統一採用 `from_domain`；現行實作完全對齊 `spec.md`。
