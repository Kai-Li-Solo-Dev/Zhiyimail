# AGENTS.md — zhiyimail

- **Maintainer 第一關（必讀 `skills/structure-map/SKILL.md`）**：在呼叫 `zhiyi architect` 前，必須先完成三件事並寫入 `結構圖.md`：(1) 實際研究一個成熟同類產品的分層結構與來源、(2) 列出目前結構、(3) 並排整理目標結構，並拿一筆真實輸入乾跑到每個入口函式顆粒度（確認自然落在 `<=25 行 / <=6 路數` 內）。保留範本佔位字將被 `zhiyi architect` 直接擋下。
- **Spec 只寫需要（WHAT），禁抄舊實作（HOW）**：`原話.md` 必須從真實需求與目標語言本身規則出發，禁止把舊程式的實作細節抄進規格。改寫既有行為時，改完 `原話.md` 先給 Human Owner 確認再跑 `zhiyi architect`。
- 本產品遵循 Zhiyi 工程紀律：所有 `py工作/<單元>/` 必須經由 `check-prep` → `architect` → `check-design` → `audit` → `build-unit` → `build` 產出，禁止直接手寫單元實作檔（即使你自己會寫也不能跳過產線，否則會繞過盲工人與複雜度門禁）。
- **FLAG 就是停（含重試上限）**：若 `zhiyi audit` 回傳 `FLAG`，必須立刻停下。標示 `[HUMAN_DECISION]` 或涉及規格範圍／矛盾的 FLAG **必須先問 Human Owner 拍板**；標示 `[AUTO_FIX]` 的設計／測資遺漏可用 `zhiyi architect <單元> --only <fn> "說明"` 局部修正後重跑 `zhiyi audit`。任何單一關卡連續重試 **最多 2 次**，超過必須停下來回報 Human Owner，禁止原地打轉或自行放行 `FLAG`。
- **Maintainer 逐條核對**：跑完 `zhiyi architect` 後，親自核對 `原話.md` 的每條編號需求（特別是迴圈終止條件、跨函式呼叫、邊界與四捨五入）是否都明確寫進 `設計.md` 與 `cases_*.json`。
- **規格模糊就問人**：遇到 `原話.md` 未定義清楚的邊界行為（例如月底日期夾緊、四捨五入、平手排序），停下來問 Human Owner，禁止自行猜測。
- 進度與環境檢查請執行 `zhiyi doctor` 與 `zhiyi status .`。
