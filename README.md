# zhiyimail v1.3（給人與 AI 共用的 Fail-Closed Gmail 清理與地圖引擎）

`zhiyimail` 是一套專為大型 Gmail 收件匣（10,000～200,000+ 封信）設計的 **Fail-Closed（寧可漏清、絕不誤殺）** 兩層清理引擎（Apache-2.0 授權）：
- **Layer 1（`big_map`）**：只讀 `format=metadata` 並支援 429 斷點續掃，幾分鐘內畫出全信箱鳥瞰地圖（`BIG_MAP.md`，強制 `MAP_ONLY` 絕不刪信），同時彙整訂閱清單（`SUBS.md`）。
- **Layer 2（`gmail_seam` + Rust `zhiyimail-core` + `hygiene_rules`）**：僅針對你和 AI 從地圖挑出的區塊拉取 `format=full` 全文，通過 4 道 Rust 硬保護防線（政府網域、銀行／發票／驗證碼、純 HTML 內文還原、64 KB 誠實截斷、`SENT` 跨討論串保護），產出三層決策卡片（`DECISIONS.md`）與逐筆 `fsync` JSONL WAL 差量貼標籤，**永遠不直接永久刪除信件**。

## 1. 本機環境準備（Windows / macOS / Linux）

```bash
# 1. 編譯 Rust 核心（產生 target/release/zhiyimail-core）
cargo build --release

# 2. 跑完整端對端驗收（應看到 24/24 PASS）
python3 -m unittest discover -s tests -v

# 3. 安裝 Gmail API 相依套件
pip install -r requirements-local.txt
```

## 2. 取得本機 Google OAuth 憑證（只需設定一次）

1. 前往 Google Cloud Console 建立個人專案並啟用 **Gmail API**。
2. 到 **OAuth 同意畫面** 選「外部」，把自己的 Gmail 加入測試使用者。
3. 到 **憑證 → 建立憑證 → OAuth 用戶端 ID → 電腦版應用程式（Desktop app）**，下載 JSON 重新命名為 `credentials.json` 放於專案根目錄（已列於 `.gitignore`）。

## 3. 五個極簡人機動詞

### 動詞 1：`map` — 畫全信箱大地圖（只讀 `metadata`，支援斷點續掃，絕不刪信）
```bash
python3 adapters/gmail_local_adapter.py map --query "in:inbox" --max-messages 5000 --out-dir out
```
產出 `out/BIG_MAP.md`（大分類鳥瞰、Top 寄件網域熱區含 2 年以上舊信統計與下鑽指令、年份熱區）。

### 動詞 2：`rescue` — 撈垃圾信與垃圾桶裡誤刪的重要信
```bash
python3 adapters/gmail_local_adapter.py rescue --include-trash --out-dir out
```
產出 `out/RESCUE.md`（清楚區分 `[SPAM]`/`[TRASH]` 建議救回信與 `⚠️ 疑似假冒釣魚`，絕不自動加白名單）。

### 動詞 3：`subs` — 盤點不想收的訂閱電子報與退訂連結
```bash
python3 adapters/gmail_local_adapter.py subs --out-dir out
```
產出 `out/SUBS.md`（寄件人、封數、共用前綴警示 `⚠️` 與安全退訂連結；提醒整域封存前須先執行 `check`）。

### 動詞 4：`check` — 下鑽目標區塊全文嚴查（產出決策卡與清理計畫）
```bash
python3 adapters/gmail_local_adapter.py check \
  --query "from:mall.example.com older_than:2y" \
  --max-messages 500 \
  --scan-complete \
  --out-dir out

python3 adapters/gmail_local_adapter.py plan \
  --out-dir out \
  --approve-cards "CARD-01,CARD-02"
```

### 動詞 5：`apply` & `undo` — 預演 → 差量貼標籤 → 一鍵 WAL 還原
```bash
# 預演（不碰 Gmail）
python3 adapters/gmail_local_adapter.py apply --plan out/cleanup_plan.json --dry-run

# 正式套用（動態解析所有自訂標籤並逐筆 fsync 寫入 cleanup_plan.wal.jsonl）
python3 adapters/gmail_local_adapter.py apply --plan out/cleanup_plan.json

# 後悔或中途撞 429 一鍵逆序復原
python3 adapters/gmail_local_adapter.py undo --wal out/cleanup_plan.wal.jsonl
```
