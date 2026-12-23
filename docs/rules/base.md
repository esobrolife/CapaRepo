# 通用核心規則（Base Rules）

適用於 Codex、Antigravity、Gemini CLI 與 Claude Code。通用主檔位於總庫 `docs/rules/` 及 `docs/coding-standards.md`。專案要求以其 `AGENTS.md` 及適用的補充規則為準。`CLAUDE.md` 以 `@AGENTS.md` 引入，修改主檔並維護索引與連結，避免重複內容。

## 日常工作

- 日常從專案目錄操作，先核對使用者指示與授權。跨專案修改從總庫規劃，核對各目標及可寫範圍。保留既有工作與專案自訂檔案。
- 新對話先讀本檔與[編碼慣例](../coding-standards.md)。已有 `.capa/rules/` 就優先讀取掛載並核對主檔及實際補充規則。未掛載也讀總庫通用規則。讀取權限不授權安裝、寫入或變更掛載。
- 只讀 `.local.env` 必要的目錄欄位，不執行設定檔。掛載失效、來源矛盾或私人目錄不可用時說明缺口，保留可獨立完成的工作。不得自行改存公庫或全域位置。
- 只有使用者選定的工具入口可寫入總庫位置和讀取指令。專案設定、私人資料、憑證、專案規則、Skills 及專案清單不得寫入全域檔案。公庫另禁止本機絕對路徑、私人語料、公司資訊及私有 Skill。

## 依任務讀取

從本檔在總庫的實體位置解析下列連結。也可在總庫執行 `python3 -B scripts/read_rules.py <專案目錄> --topic <主題>`。多項任務可重複指定 `--topic`。一般開發無須預先載入詳細作業規範。

- **skills**　每次建立、引入、安裝或更新 Skill 前，先重讀[分流、查重、命名與同步](skills.md)。先查私庫、公庫和本機快取，更新回原主檔。新建自製 Skill 預設私人，使用 `PRIVATE_REPO_DIR/private-skills/` 及個人分組。跨專案或加入 `default` 不代表同意公開。只有明確指定且適合公開的項目才進公庫。不要自行改用單一工具的全域目錄。
- **mounts**　調整 Bundle、掛載、同步或自動讀取前，讀[掛載流程](mounts.md)。沿用既有分組、受管標記與 `.git/info/exclude`，不得修改目標 `.gitignore` 或覆蓋既有 `AGENTS.md`、`CLAUDE.md`。不擴大到未選定的專案。
- **knowledge**　查詢先讀 `KNOWLEDGE_DIR/_index.md` 再定位需要的筆記。每次寫入、更新、搬移或刪除前，先重讀[知識庫分類、格式、索引與同步](knowledge.md)。預設私人，僅匯出已確認公開的內容。先保護目的端未保存的變更。
- **checks**　建立、盤點或更新開發防錯機制時，讀[共通審查標準](../development-checks.md)。若已提供對應的 Setup Skill，可用它選擇及驗收適合專案的檢查。一般開發直接使用既有入口。
