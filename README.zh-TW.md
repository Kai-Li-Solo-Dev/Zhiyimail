# Zhiyimail

> Zhiyi（執藝）—— 出自《左傳·襄公十四年》：「工執藝事以諫」
> "Craftspeople hold fast to their craft to keep things in check."

[English](README.md) | 繁體中文

**給人類與 AI Agent 共用的本機 Fail-Closed 信箱安全護欄** —— 零雲端、純本機 Rust + Python 引擎，專為 10,000～200,000+ 封大型 Gmail／IMAP 收件匣設計，寧可漏清、絕不誤殺。

![Zhiyimail 兩層安全防護架構](docs/images/how-it-works.zh-TW.jpg)

## 為什麼需要 Zhiyimail？

直接讓 AI 接管信箱有三大風險：幾十萬封原始 HTML 會瞬間塞爆 context、LLM 誤判或釣魚信的 Prompt Injection 可能誤刪重要信件、永久刪除無法挽回。`Zhiyimail` 一次解決這三個問題：

- **純 Rust 零 LLM 硬保護核心（`zhiyimail-core`，零外部套件）**：4 道確定性防線鎖死保護 2FA 恢復碼、銀行刷卡／對帳單、電子發票、政府網域（`.gov` / `.gov.tw`）、合約、星號與你回覆過的討論串（`SENT` 錨點）。
- **省掉 99% Token（兩層架構）**：Layer 1（`map`）只讀標頭（強制 `MAP_ONLY` 絕不刪信，支援斷點續掃）產出 1 頁 `BIG_MAP.md` 與去重 `SUBS.md`；Layer 2（`check`）僅對你和 AI 挑出的區塊拉取全文嚴查。
- **零 Block 重疊＋永遠可還原 WAL**：永不執行永久刪除。`apply` 只會差量加上 `Zhiyi-ToDelete` 標籤並移出收件匣，每筆寫入前先 `fsync` 落盤 JSONL Write-Ahead Log，隨時一鍵 `zhiyimail undo` 完整復原。
- **30 秒上手（免 Google Cloud OAuth）**：走標準 IMAP ＋ 16 碼 Gmail 應用程式密碼（同時支援 Gmail、iCloud、Yahoo、Fastmail，零 Python 外部套件）。

## 30 秒快速設定

![30 秒快速設定圖解](docs/images/how-to-setup.zh-TW.jpg)

### 步驟 1：安裝
```bash
# 安裝 Rust 硬保護核心
cargo install zhiyimail-core

# 安裝 Python CLI
pip install zhiyimail
```
*（或從原始碼建置：`cargo build --release`，再將 `adapters/imap_local_adapter.py` 連結到 `~/.local/bin/zhiyimail`。）*

### 步驟 2：取得 16 碼 Gmail 應用程式密碼（免進 Google Cloud Console）
1. 確認 Google 帳號已開啟 **兩步驟驗證（2-Step Verification）**。
2. 打開 Gmail 網頁版 → 右上角 **設定（齒輪）→ 查看所有設定 → 轉寄和 POP/IMAP** → 勾選 **啟用 IMAP** 並儲存。
3. 打開 **https://myaccount.google.com/apppasswords**，輸入名稱 `zhiyimail`，點擊 **「建立」**。
4. 複製跳出來的 **16 碼英文字母**（隨時可回同一頁一鍵撤銷）。

### 步驟 3：登入一次就完成
```bash
zhiyimail login
```
輸入完整 Gmail 帳號（含 `@gmail.com`）與 16 碼應用程式密碼。現場驗證通過後會以權限 `600` 安全存於 `~/.config/zhiyimail/credentials.env`（絕不進 Git），之後不管你自己用或交給 AI 用，都不再詢問密碼。

---

## 交給 AI Agent 使用（推薦）

將本專案的 [SKILL.md](SKILL.md) 放入你的 AI skills 目錄（例如 Antigravity 的 `~/.gemini/config/skills/zhiyimail/SKILL.md`，或 Claude Code / OpenClaw），之後直接講人話即可：

- 「幫我看看信箱裡都是誰在寄信、有哪些不想收的訂閱？」
- 「幫我檢查垃圾信裡有沒有漏掉的重要信件」
- 「幫我把 GitHub PR 通知或兩年前的促銷廣告安全清掉」

AI 會自動先跑唯讀總覽、列出 `DECISIONS.md` 決策卡讓你點頭，再經過 `--dry-run` 才貼標籤。

---

## 手動 5 個極簡動詞

```bash
# 1. 一鍵唯讀總覽（自動跑完 map + subs + rescue，絕不改動信箱）
zhiyimail overview --max-messages 500 --rescue-max 100

# 2. 從 BIG_MAP.md 挑區塊下鑽全文嚴查（產出 DECISIONS.md 決策卡）
zhiyimail check "from:github.com" --max-messages 200 --min-age-days 0 --out-dir out_slice

# 3. 合併 Pass 與你核准的卡片，產出 SHA-256 簽章清理計畫（強制 0 Block 重疊）
zhiyimail plan --out-dir out_slice --approve-cards "CARD-01"

# 4. 先預演（Dry-Run），確認後再貼標籤（永不永久刪除）
zhiyimail apply --plan out_slice/cleanup_plan.json --dry-run
zhiyimail apply --plan out_slice/cleanup_plan.json

# 5. 後悔時隨時一鍵 WAL 逆序還原
zhiyimail undo --wal out_slice/cleanup_plan.wal.jsonl
```

## 進階選項：Google Cloud OAuth Gmail API 轉接器

若偏好使用 Gmail REST API OAuth，專案亦內建 [adapters/gmail_local_adapter.py](adapters/gmail_local_adapter.py)：
```bash
pip install "zhiyimail[gmail-oauth]"
python3 adapters/gmail_local_adapter.py map --query "in:inbox" --max-messages 500 --out-dir out
```

## 驗證

```bash
cargo build --release
python3 -m unittest discover -s tests -v   # 29/29 E2E 端對端驗收（需先建置 Wheel：python -m build --wheel --outdir dist）
```

## License

Apache License 2.0 — 詳見 [LICENSE](LICENSE)。
