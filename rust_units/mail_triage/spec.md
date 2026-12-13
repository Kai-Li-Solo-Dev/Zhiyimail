# mail_triage 規格書（v1.1）

## 原話與終點
對應 `結構圖.md` 單元 2：`mail_triage`（語言：rust｜依賴：`core_verdict`）。
高速正規化與正交語意大分類引擎，純 `std`、零 I/O，負責將原始郵件紀錄正規化為可安全送入 `core_verdict` 的結構，同時產出給 AI 閱讀的頭尾摘要與 v1.1 正交語意大分類（讓社交私訊／社交摘要、人資回覆／配對簡式版、開發者系統通知、內容電子報與折扣促銷互不污染）。

## 範圍與邊界
- **範圍內**：純 Rust `std` 零 I/O 正規化與大分類函式（RFC 5322 位址解析、文末免責聲明剝離、64 KB UTF-8 安全截斷、頭尾 2 句摘要、13 類正交語意大分類與統計）。
- **範圍外**：不進行檔案或網路 I/O、不呼叫 LLM、不執行最終刪除判定（交由 `core_verdict`）。

## 要求
1. **RFC 5322 寄件人位址與網域解析（防偽造）**：
   - 從 `from_raw` 安全萃取純 email 位址與 `from_domain`（均以 ASCII 小寫化並去除前後空白）。
   - 若含成對 `<...>`，取最後一組 `<...>` 內含單一 `@` 的位址（不受顯示名稱中含 `@` 偽造影響）。
   - 若無 `<...>`，取空白分隔中含單一 `@` 且網域含 `.` 的 token；格式不合法或缺少 `@` 或網域無 `.` 時回傳空字串，絕不 panic。

2. **文末最後一段制式免責聲明安全剝離**：
   - 僅檢查正文「最後一個非空段落」（以 `\n\n` 或 `\r\n\r\n` 切分；若非空段落數 `< 2`，永不剝離）。
   - 僅當最後一段包含制式免責關鍵詞（大小寫不敏感：`confidentiality notice`、`privileged and confidential`、`intended solely for the use of`、`本郵件僅供指定收件人`、`機密資訊`、`請立即刪除本郵件`）且該段位元組長度 `<= 1200` 時，剝離最後一段並回傳 `(cleaned_body, true)`；否則保留原正文回傳 `(body, false)`。

3. **64 KB 全文保護上限與安全 UTF-8 截斷**：
   - 先執行免責聲明剝離，再檢查結果位元組長度是否超過 `65536`（64 KB）；超過則在合法 UTF-8 字元邊界截斷至 `<= 65536` 位元組並標記 `body_truncated = true`。

4. **頭尾各 2 句 AI 摘要萃取**：
   - 從正規化後正文依句末符號（`.`、`!`、`?`、`。`、`！`、`？`、換行）切分非空句子，萃取 `head_snippet`（前 2 句以空白連接）與 `tail_snippet`（後 2 句以空白連接）；總句數 `<= 2` 時 `tail_snippet` 為空；各自截斷至最多 `300` 個字元。

5. **13 類正交語意大分類與批次統計（v1.1 升級）**：
   - 定義 `BroadCategory`（13 類）：
     `SpamFolder`、`FinanceImportant`、`SocialDm`、`SocialDigest`、`HrApplicantReply`、`HrMatchingDigest`、`BookingOrder`、`FinanceRelatedNotice`、`SystemDevNotice`、`PromoNewsletter`、`ContentNewsletter`、`HumanConversation`、`Other`。
   - 嚴格依下列優先順序判定單封信大分類（確保正交不互混）：
     1. `in_spam == true` → `SpamFolder`。
     2. `is_starred || user_replied`、或 `labels` 含 `SENT`/`DRAFT`、或網域屬 `.gov`/`.gov.tw`/`.gov.`、或主旨／正文含硬保護金融／法務／永久安全詞（中文：`發票`/`收據`/`對帳單`/`帳單`/`報稅`/`保單`/`合約`/`收款確認`/`實際支付`/`消費授權`/`消費彙整`/`刷卡消費`/`登入成功通知`；英文詞界含複數：`invoice(s)`/`receipt(s)`/`billing`/`statement(s)`/`tax`/`contract(s)`/`recovery code(s)`/`backup code(s)`）→ `FinanceImportant`。
     3. 社交信件（`labels` 含 `CATEGORY_SOCIAL` 或網域為 `facebookmail.com`/`twitter.com`/`linkedin.com`/`tumblr.com`/`instagram.com`）：
        - 若 `from_addr` 以 `messages@` 開頭，或主旨／正文含 `傳送了一則訊息給你`/`sent you a message`/`direct message`（忽略大小寫）→ `SocialDm`。
        - 否則 → `SocialDigest`。
     4. 人資招募信件（網域含 `1111.com.tw`/`104.com.tw` 或主旨／正文含 `求職者`/`面試`/`履歷代碼`/`undangan wawancara`）：
        - 若主旨／正文含 `配對簡式版`/`配對信`/`符合條件` → `HrMatchingDigest`。
        - 否則 → `HrApplicantReply`。
     5. 訂票／訂單通知（主旨／正文含 `訂票確認`/`booking confirmation`/`訂單資訊`/`訂單編號`/`機票`/`入住`，忽略大小寫）→ `BookingOrder`。
     6. 金融／券商關聯通知（網域含 `bank`/`cathay`/`bok.com.tw`/`sec.com.tw`）→ `FinanceRelatedNotice`。
     7. 開發者／系統帳號通知（網域為 `github.com`/`gitlab.com`/`pypi.org`/`crates.io`/`gogoro.com`，或網域含 `jira`/`sentry`/`circleci`，或主旨／正文含 `會員驗證`/`verify your email`/`confirm your email`/`登入`）→ `SystemDevNotice`。
     8. 折扣促銷信（`(has_list_unsubscribe || is_bulk_auto)` 且主旨明確含促銷詞：`優惠`/`特惠`/`特價`/`折扣`/`折價`/`現折`/`滿額`/`周年慶`/`限時`/`促銷`/`sale`/`off`/`deal(s)`/`markdown(s)`/`promo`/`coupon`/`discount`）→ `PromoNewsletter`。
     9. 內容型電子報／訂閱動態（`has_list_unsubscribe || is_bulk_auto`、或 `labels` 含 `CATEGORY_PROMOTIONS`、或網域為 `medium.com`/`substack.com`/`jamesclear.com`、或寄件人前綴為 `newsletter@`/`news@`/`digest@`/`healthbeat@`）→ `ContentNewsletter`。
     10. `!is_bulk_auto && !has_list_unsubscribe` 且（主旨以 `re:`/`fwd:`/`回覆:`/`轉寄:` 開頭，或寄件者不帶 `noreply`/`no-reply`/`notifications`/`alerts` 前綴）→ `HumanConversation`。
     11. 其餘 → `Other`。
   - 提供單封整合封裝函式 `triage_email` 產出 `TriageRecord` 及批次分類統計函式 `summarize_categories`。

6. **實作與簡單度限制**：
   - 純 Rust `std`（零外部 crate、零 I/O），相容 `rustc 1.63.0`（edition 2021）。
   - 禁止 `unsafe`、`.unwrap()`、`.expect()`。
   - 每個函式須滿足 `CC <= 10`、最大巢狀深度 `<= 3`、非空行數 `<= 40`。
