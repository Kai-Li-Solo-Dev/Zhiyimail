VERDICT: PASS

# Cold Audit Report (v1.1) — `core_verdict`

## 稽核範圍與基本統計
- **檢視檔案**：`結構圖.md`（v1.1）、`rust_units/core_verdict/spec.md`（v1.1）、`型別.rs`、`design.md`（v1.1）、全部 20 份 `prompt_*.txt` 與 20 份 `cases_*.json`（共 152 筆測試案例；其中 v1.1 新增 `is_gov_domain`、`is_finance_domain`、`find_digit_code_otp` 3 支函式，並更新 `find_otp_keyword`、`find_hard_protect_keyword`、`check_hard_protect`、`check_clear_pass`、`evaluate_email` 5 支函式）。
- **目標環境與上限**：`rustc 1.63.0`（純 `std`、零外部 crate、零 I/O）；單函式上限 `CC <= 10`、最大巢狀 `<= 3`、非空行 `<= 40`。

## 1. v1.1 `spec.md` 條款覆蓋審查

| v1.1 條款 | 審查結果 | 設計、提示詞與測例覆蓋依據 |
| :--- | :--- | :--- |
| **`.gov` 無例外硬保護** | 完整覆蓋 | `is_gov_domain`（`design.md` L28–34）大小寫不敏感比對 `.gov` / `.gov.tw` / `.gov.`，7 筆測例涵蓋正反例與空白大寫；`check_hard_protect` 第 2 步（`design.md` L147）置於過期 OTP 與關鍵字前無條件硬保護（`rule_id = "hard.gov_domain"`），並透過 `apply_spam_protection` 正確分流 `in_spam && auth_status == "fail"`（`Undecided + phishing_suspect=true`）與 `auth_status == "pass"`（`Block + spam_rescue_review=true`），於 `cases_check_hard_protect.json`（4 筆）與 `cases_evaluate_email.json`（`esta_gov_expired_otp_still_blocked`）完整驗證。 |
| **英文單複數詞界** | 完整覆蓋 | `find_hard_protect_keyword`（`invoice(s)`、`receipt(s)`、`statement(s)`、`contract(s)`、`agreement(s)`、`recovery code(s)`、`backup code(s)`）、`find_otp_keyword`（`verification code(s)`）與 `check_clear_pass`（`deal(s)`、`markdown(s)`）皆完整列入；因 `has_ascii_word` 檢查左右 ASCII 詞界，單數詞不會遮蔽複數詞，`cases_find_hard_protect_keyword.json`、`cases_find_otp_keyword.json`、`cases_check_hard_protect.json` 與 `cases_check_clear_pass.json` 均已覆蓋複數測例。 |
| **台灣金融與登入警示** | 完整覆蓋 | `find_hard_protect_keyword` 納入 `收款確認`、`實際支付`、`消費授權`、`消費彙整`、`刷卡消費`（`hard.finance`）與 `登入成功通知`（`hard.security`），且 `has_charge_with_amount` 維持完整中英文扣款動詞與金額偵測；對應測例於 `cases_find_hard_protect_keyword.json`（5 筆）與 `cases_check_hard_protect.json`（`tw_login_success_notice_blocked`）全數驗證。 |
| **`<數字> digit code(s)` OTP** | 完整覆蓋 | 新增 `find_digit_code_otp`（`design.md` L63–75）處理 `<數字> digit code(s)` 與 `<數字>-digit code(s)`，具左右 ASCII 詞界且無多字節 UTF-8 切片風險（7 筆測例涵蓋空格、連字號、單複數、無前導數字、`A4-digit code` 與 `6-digit coder`）；已串接至 `find_otp_keyword`、`check_hard_protect`（近期 OTP）與 `check_clear_pass`（`expired_nonstandard_digit_code_otp_pass`）。 |
| **移除 `CATEGORY_PROMOTIONS` 盲放行** | 完整覆蓋 | `check_clear_pass`（`design.md` L170–176）徹底移除以 `CATEGORY_PROMOTIONS` 標籤放行之條件，促銷 `PASS` 強制要求主旨命中正向促銷詞；`cases_check_clear_pass.json` 以 3 筆測例（含 `content_newsletter_edx_with_category_promotions_undecided`）驗證落 `Undecided`。 |
| **金融網域保護** | 完整覆蓋 | `is_finance_domain`（`design.md` L36–43）涵蓋 `spec.md` L28 全部 10 組銀行／券商特徵詞（8 筆測例）；`check_clear_pass`（`design.md` L175）於命中主旨促銷詞後檢查 `is_finance_domain(&email.from_domain)`，命中即攔截改判 `Undecided`（`gate_id = "gate.v1.clear_pass"`、`rule_id = "conflict.finance_domain_promo"`、`matched_field = "from_domain"`），於 `cases_check_clear_pass.json` 與 `cases_evaluate_email.json` 完整驗證。 |

## 2. Blind Builder 提示詞完備性審查（`prompt_*.txt` vs `cases_*.json`）

- **三方契約同步**：全部 20 份 `prompt_*.txt` 的 `def` 簽章、`terms.upstream` 宣告與 `design.md` 完全一致；所有 20 份 `cases_*.json` JSON 結構合法、檔名與函式名相符、無重複案例名稱。
- **無隱藏陷阱驗證**：
  - **關鍵字優先順序明確**：`prompt_find_hard_protect_keyword.txt` L11–13 固定三組與詞表順序（`"消費授權"` 位於 `"刷卡消費"` 之前，對應 `tw_finance_auth_and_card` 回傳 `"消費授權"`）；`prompt_has_charge_with_amount.txt` L14 固定動詞順序（`"charged"` 位於 `"renewed"` 之前，對應 `cross_field_charge_amount_blocked` 命中 `"body_clean"`）。
  - **大小寫與上下文切片明確**：`find_digit_code_otp` 明定回傳 `lower[start..end]`（全小寫），而 `extract_context` 以小寫索引切原字串保留原始大小寫（如 `"Spring 30% OFF"` 與 `"Two-factor recovery codes"`），與測例預期值完全吻合。
  - **回傳欄位與 `rule_id` 無歧義**：`hard.gov_domain`、`conflict.finance_domain_promo`、`pass.expired_otp`、`pass.bulk_promo_signal`、`default.undecided` 對應之 `gate_id`、`matched_field`、`matched_context` 與 `gates_passed` 皆在 `must_do` 逐欄寫明。
  - **既有回歸相容**：核對 `cases_reconcile_and_finalize.json` 等未改動測例，皆未依賴已移除之 `CATEGORY_PROMOTIONS` 盲放行或金融網域促銷放行，無跨函式回歸風險。

## 3. Rust 簡單度與 `rustc 1.63.0` 可行性審查

| 函式（v1.1 新增／改動） | 預估 CC | 最大巢狀 | 預估非空行 | 判定 |
| :--- | :---: | :---: | :---: | :--- |
| `is_gov_domain`（新增） | 3 | 0 | ~4 | 通過 |
| `is_finance_domain`（新增） | 1 | 0 | ~5 | 通過 |
| `find_digit_code_otp`（新增） | ~8 | 2 | ~18 | 通過 |
| `find_otp_keyword`（改動） | ~3 | 1 | ~12 | 通過 |
| `find_hard_protect_keyword`（改動） | ~6 | 2 | ~25 | 通過 |
| `check_hard_protect`（改動） | ~6 | 2 | ~25 | 通過 |
| `check_clear_pass`（改動） | ~9 | 2 | ~32 | 通過（須依鏈式寫法） |
| `evaluate_email`（改動） | 4 | 1 | ~8 | 通過 |

- 所有設計皆僅使用 `rustc 1.63.0` 穩定標準庫 API（`matches!`、`bool::then`、`Option::flatten`、`Option::copied`、`usize::from(bool)`、`to_ascii_lowercase`），不依賴 `use` 敘述，符合 `terms.scope` 約束。

## 4. 非阻斷提醒（Non-blocking Observations）

1. **`check_clear_pass` 緊貼 CC 上限（預估 CC ≈ 9）**：Blind Builder 實作 `check_clear_pass` 時應採 `bulk_ok.then(|| ...).flatten()` 與 `low.match_indices("% off").any(...)` 鏈式組合子，避免以多層巢狀 `if` 或 `for` 展開 `"% off"` 檢查而超過 `CC <= 10` 或巢狀 `<= 3`。
2. **`spec.md` 第 52 行文字殘留**：`spec.md` 第 52 行英文促銷詞列表仍寫作 `sale/off/deal/...`，而 `結構圖.md` 第 54 行、`design.md` 第 170–174 行、`prompt_check_clear_pass.txt` 第 13–18 行與 `cases_check_clear_pass.json`（`m_off` 反例與 `m_poff` 正例）皆已一致規範為 `"% off"` 並嚴禁獨立 `"off"`。建議後續同步更正 `spec.md` 第 52 行文字以消除閱讀歧義。
3. **`find_digit_code_otp` 混合句測例建議**：現有實作採 `match_indices("digit code")` 走訪，可正確跳過前面無效命中並找到後續有效詞形；目前 7 筆測例皆為單一候選詞，後續迭代可視需要補充一筆「無效命中後接有效命中」的混合句測例。
