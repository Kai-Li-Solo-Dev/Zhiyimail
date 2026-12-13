# zhiyimail v1.2（Fail-Closed 收件匣清理與決策卡片引擎）

`zhiyimail` 是一套專為大型 Gmail 收件匣（10,000～200,000+ 封信）設計的 **Fail-Closed（寧可漏清、絕不誤殺）** 清理引擎（Apache-2.0 授權）：
- **Rust 核心（`zhiyimail-core`）**：零外部套件（純 `std`），負責 4 道安全防線（政府網域、銀行／發票／驗證碼硬保護、13 類正交語意分流與跨切片對帳）。
- **Python 衛生、接縫與外殼層（`hygiene_rules` + `gmail_seam` + `mail_shell`）**：
  - `hygiene_rules`：把 `Undecided` 信件整理成三層人機協作決策卡片（`CARD-01`...），攔截共用寄件前綴（`notice@`、`service@` 等），並以 SHA-256 計畫雜湊保護清理計畫。
  - `gmail_seam`（v1.2 新增受管單元）：負責純 HTML 可見文字回退、禁止上游靜默截斷、`sent_thread_ids` 跨討論串回覆錨點、動態全自訂標籤收集（涵蓋 `Zhiyi-ToDelete` 與 `Zhiyi-SpamTrash`），以及全產品唯一權威的逐筆 JSONL Write-Ahead Log 還原狀態機。
- **本機 Gmail API 轉接器（`adapters/gmail_local_adapter.py`）**：預設只用 `gmail.readonly` 唯讀權限掃描；實際套用時只做差量貼標籤與逐筆 `fsync` JSONL WAL，**永遠不直接永久刪除信件**。

## 1. 本機環境準備（Windows / macOS / Linux，適用 Antigravity）

請確認電腦已安裝：
- **Rust（`cargo`）**
- **Python 3.10+**

在專案根目錄執行：

```bash
# 1. 編譯 Rust 核心（產生 target/release/zhiyimail-core）
cargo build --release

# 2. 跑一次端對端驗收確認環境正常（應看到 20/20 PASS）
python3 -m unittest discover -s tests

# 3. 安裝 Gmail API 相依套件
pip install -r requirements-local.txt
```

## 2. 取得本機 Google OAuth 憑證（只需設定一次）

1. 前往 Google Cloud Console 建立一個個人專案，啟用 **Gmail API**。
2. 到 **OAuth 同意畫面（OAuth consent screen）** 選「外部（External）」，把自己要掃描的 Gmail 加入測試使用者（Test users）。
3. 到 **憑證（Credentials）→ 建立憑證 → OAuth 用戶端 ID → 應用程式類型選「電腦版應用程式（Desktop app）」**。
4. 下載 JSON 檔案，重新命名為 `credentials.json` 並放在本專案根目錄（已列入 `.gitignore`，不會被 Git 追蹤）。

## 3. 標準四步安全操作流程

### 步驟 A：唯讀掃描（完全不修改信箱）
先從 500 封試跑開始，熟悉後再把 `--max-messages` 放大：

```bash
python3 adapters/gmail_local_adapter.py scan \
  --query "in:inbox older_than:1y" \
  --max-messages 500 \
  --slice-size 200 \
  --scan-complete \
  --out-dir out
```

跑完後會產出：
- `out/summary.md`（可以直接丟給 Antigravity 一起審核的總覽表）
- `out/decision_cards.json`（每張卡片對應的分類、層級與雙用途警示）
- `out/recommendations.json`（退訂清單、安全網域規則、垃圾信救援候選）

### 步驟 B：挑出核准的卡片，產出清理計畫（離線）
假設你看完 `out/summary.md` 後，決定讓系統處理 `Pass` 信件再加上 `CARD-01,CARD-02`：

```bash
python3 adapters/gmail_local_adapter.py plan \
  --out-dir out \
  --approve-cards "CARD-01,CARD-02"
```

（即使你誤填了含 `Block` 信件的編號，引擎的零 `Block` 重疊不變量也會強制濾除。）

### 步驟 C：先預演（Dry-Run），確認後再貼標籤

```bash
# 預演（不碰 Gmail）
python3 adapters/gmail_local_adapter.py apply --plan out/cleanup_plan.json --dry-run

# 正式套用（只會差量貼標籤並移出 INBOX，同時逐筆 fsync 寫入 cleanup_plan.wal.jsonl）
python3 adapters/gmail_local_adapter.py apply --plan out/cleanup_plan.json
```

### 步驟 D：如果後悔了（或中途撞 429 中斷），一鍵 WAL 還原

```bash
python3 adapters/gmail_local_adapter.py rollback --wal out/cleanup_plan.wal.jsonl
```

確認 `Zhiyi-ToDelete` 裡的信都沒問題後，再到 Gmail 網頁版搜尋 `label:Zhiyi-ToDelete` 自行決定封存或清空即可。
