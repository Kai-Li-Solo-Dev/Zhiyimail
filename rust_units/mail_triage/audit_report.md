VERDICT: PASS

# Unit 2 (`mail_triage`, Rust) v1.1 獨立冷稽核報告

## 稽核範圍與唯讀確認
- **受檢檔案**：`結構圖.md`、`rust_units/mail_triage/spec.md`、`型別.rs`、`design.md`，以及全部 20 組 `prompt_*.txt` 與 `cases_*.json`（共 **121 筆**測試案例）。
- **角色紀律確認**：全程僅讀取受檢檔案並將稽核結論寫入 `audit_report.md`，未修改 `design.md`、`cases_*.json` 或產品碼 `mail_triage.rs`。
- **總體結論**：v1.1 設計、型別定義、20 份盲寫提示詞與 121 筆測試案例在規格對齊度、盲寫一次通過可行性及 `rustc 1.63.0` 複雜度限制三項面向皆完全達標，無阻斷性缺陷；附 3 項不影響編譯與正確性的非阻斷性備註。

---

## 1. 13 類 `BroadCategory`、`CategorySummary` 與 v1.1 `spec.md` 優先順序對齊度

- **型別定義（`型別.rs`）**：
  - `BroadCategory` 完整定義 13 個變體，順序與 `spec.md` 完全一致：`SpamFolder`、`FinanceImportant`、`SocialDm`、`SocialDigest`、`HrApplicantReply`、`HrMatchingDigest`、`BookingOrder`、`FinanceRelatedNotice`、`SystemDevNotice`、`PromoNewsletter`、`ContentNewsletter`、`HumanConversation`、`Other`。
  - `CategorySummary`（`derive(Default)`）包含 `total` 及全部 13 類 snake_case 計數欄位；`tally_high_category`（前 6 類）與 `tally_low_category`（後 7 類）互斥且窮舉全部 13 類，搭配 `summarize_categories` 無漏算或重複計算風險。
- **11 層優先順序逐項驗證（`classify_priority_high` 1～5 層 ＋ `classify_broad_category` 6～11 層）**：

| 優先層級 | 目標類別 | `spec.md` v1.1 規則 | 設計／提示詞與測資對應 | 判定 |
| :---: | --- | --- | --- | :---: |
| 1 | `SpamFolder` | `in_spam == true` | `classify_priority_high` 第 1 步；測資驗證壓過 `FinanceImportant` 與 `SocialDm` | 通過 |
| 2 | `FinanceImportant` | `is_starred \|\| user_replied`、`SENT`/`DRAFT`、`.gov`/`.gov.tw`/`.gov.`、13 個中文詞、14 個英文詞界（含複數與兩詞片語） | `is_finance_important`（9 題）逐字對齊全部詞表與 `.gov` 規則；壓過 `BookingOrder` 與 `SystemDevNotice` | 通過 |
| 3 | `SocialDm` / `SocialDigest` | `CATEGORY_SOCIAL` 或 5 個社交網域；`messages@` 或 3 個私訊詞 → `SocialDm`，否則 `SocialDigest` | `classify_social`（6 題）完整對齊網域、前綴與大小寫不敏感比對 | 通過 |
| 4 | `HrMatchingDigest` / `HrApplicantReply` | `1111.com.tw`/`104.com.tw` 或 4 個人資詞；含 3 個配對摘要詞 → `HrMatchingDigest`，否則 `HrApplicantReply` | `classify_hr`（4 題）以 `domain_matches_any` 安全比對子網域並涵蓋印尼文面試詞 | 通過 |
| 5 | `BookingOrder` | 主旨／正文含 6 個訂票／訂單詞（忽略大小寫） | `classify_priority_high` 第 5 步，完整對齊 6 詞 | 通過 |
| 6 | `FinanceRelatedNotice` | 網域含 `bank`/`cathay`/`bok.com.tw`/`sec.com.tw` | `classify_broad_category` 優先順序 6；測資驗證國泰證券促銷信不落入 `PromoNewsletter` | 通過 |
| 7 | `SystemDevNotice` | 5 個開發／平台網域、3 個網域子字串、4 個驗證／登入詞 | `is_system_dev_notice`（6 題）完整對齊全部網域與關鍵詞 | 通過 |
| 8 | `PromoNewsletter` | `(has_list_unsubscribe \|\| is_bulk_auto)` 且主旨含 10 個中文促銷詞或 9 個英文詞界促銷詞 | `is_promo_newsletter`（5 題）以 `has_ascii_word` 防止 `Official` 誤配 `off` | 通過 |
| 9 | `ContentNewsletter` | `has_list_unsubscribe \|\| is_bulk_auto`、`CATEGORY_PROMOTIONS`、3 個內容平台網域、4 個寄件前綴 | `is_content_newsletter`（6 題）完整對齊全部條件 | 通過 |
| 10 | `HumanConversation` | `!is_bulk_auto && !has_list_unsubscribe` 且回覆／轉寄前綴或非自動寄件人前綴（且 `!addr.is_empty()`） | `is_human_conversation`（6 題）完整對齊 | 通過 |
| 11 | `Other` | 其餘落入 `Other` | `classify_broad_category` 尾段預設回傳 `BroadCategory::Other` | 通過 |

---

## 2. Blind Builder 一次寫過全部 121 題可行性檢查

- **關鍵字與大小寫**：全部 20 份 `prompt_*.txt` 的 `must_do` 皆逐字列出中英文關鍵字陣列、大小寫正規化方式（`to_ascii_lowercase()`／`eq_ignore_ascii_case()`）、詞界比對函式（`has_ascii_word`）與網域邊界比對函式（`domain_matches_any`），與 `cases_*.json` 的 121 筆測資完全一致，無任何隱藏條件或未宣告的邊界規則。
- **輔助函式簽章與 `upstream` 宣告**：交叉比對全部 20 份 `prompt_*.txt`，凡 `must_do` 中呼叫的輔助函式皆已於 `terms["upstream"]` 列出**逐字完全一致**的 `pub fn` 簽章，無缺漏或型別不符。
- **既有基礎函式回歸完整性**：v1.0 的 5 個正規化／摘要函式（`validate_email_candidate`、`parse_from_address`、`strip_trailing_disclaimer`、`truncate_utf8_bytes`、`extract_head_tail_snippets`）與 `triage_email` 順序（先剝離免責聲明、再 64 KB UTF-8 安全截斷、再擷取頭尾摘要與分類）完整保留且測資全數對齊。

---

## 3. 函式複雜度（`CC <= 10` / 巢狀 `<= 3` / 40 行）與 `rustc 1.63.0` 可行性

v1.1 透過拆分 `classify_priority_high` 與 `tally_high_category` / `tally_low_category`，成功避免單函式因 13 類分支導致 CC 超標。全部 20 個函式皆可在純 `std`（edition 2021、`rustc 1.63.0`）、零 `unsafe`/`.unwrap()`/`.expect()` 下達標：

| 函式名稱 | 測資數 | 預估 CC（<= 10） | 最大巢狀（<= 3） | 預估非空行數（<= 40） | 判定 |
| --- | :---: | :---: | :---: | :---: | :---: |
| `validate_email_candidate` | 6 | 8–9 | 2 | ~14 | 通過 |
| `parse_from_address` | 7 | 7–8 | 3 | ~22 | 通過 |
| `strip_trailing_disclaimer` | 8 | 5 | 2 | ~20 | 通過 |
| `truncate_utf8_bytes` | 6 | 4 | 1 | ~8 | 通過 |
| `extract_head_tail_snippets` | 7 | 2–3 | 1 | ~15 | 通過 |
| `has_ascii_word` | 6 | 6–7 | 1 | ~10 | 通過 |
| `domain_matches_any` | 4 | 7–8 | 2 | ~12 | 通過 |
| `is_finance_important` | 9 | 6–10* | 1 | ~22 | 通過* |
| `classify_social` | 6 | 6 | 1 | ~16 | 通過 |
| `classify_hr` | 4 | 6 | 1 | ~16 | 通過 |
| `is_system_dev_notice` | 6 | 4–5 | 1 | ~14 | 通過 |
| `is_promo_newsletter` | 5 | 4 | 1 | ~12 | 通過 |
| `is_content_newsletter` | 6 | 5 | 1 | ~14 | 通過 |
| `is_human_conversation` | 6 | 5 | 1 | ~14 | 通過 |
| `classify_priority_high` | 6 | 7 | 1 | ~20 | 通過 |
| `classify_broad_category` | 15 | 7 | 1 | ~22 | 通過 |
| `triage_email` | 5 | 1 | 0 | ~18 | 通過 |
| `tally_high_category` | 3 | 7 | 1 | ~12 | 通過 |
| `tally_low_category` | 3 | 8 | 1 | ~13 | 通過 |
| `summarize_categories` | 3 | 2 | 1 | ~8 | 通過 |

---

## 4. 非阻斷性備註（Minor / Non-blocking）

1. **`is_finance_important` 的 CC 邊界提醒**：若逐條以 `if ... || ...` 撰寫且最後一條英文詞表也包成 `if ... { return true; } false`，CC 會達 11 而貼近／超過上限；若將最後一條直接作為回傳布林運算式（CC = 10），或將 `[email.subject.as_str(), body_clean]` 與 `["SENT", "DRAFT"]` 改以陣列迭代（CC = 6～8），即可穩定遠低於 `CC <= 10`。
2. **部分 `prompt_*.txt` 的 `task["called_by"]` 含過時／拓撲順序值**：`prompt_domain_matches_any.txt` 標示 `'is_gov_domain'`、`prompt_classify_hr.txt` 標示 `'is_booking_order'`、`prompt_is_human_conversation.txt` 仍留有 v1.0 的 `'is_system_notice_sender'`。因該欄位僅為參考說明，且 `def`、`must_do` 與 `upstream` 皆準確無誤，不影響盲寫實作。
3. **`design.md`／`cases_*.json` 的 `reqs` 編號習慣**：`spec.md` 頂層要求為 1～6（第 5 條下轄 1～11 優先序），`design.md`「要求對到哪個函式」與 `cases_*.json` 的 `reqs` 將第 5 條子層 6～11 直接寫作 `[5, 6]`～`[5, 11]`，屬追蹤標籤習慣差異，不影響語意與測試結果。
