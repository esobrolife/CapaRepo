# Skill 分流、命名與同步

- **自製 vs 外部引入 Skill 規範（不增加資料夾層級，直接依檔名與檔案標記）**：
  - **自製 Skill**：依使用者明確指定的名稱，否則統一加上 **`eso-` 前綴**（例如 `eso-knowledge-author`、`eso-writing`），避免與第三方撞名並方便搜尋。
  - **外部引入 Skill**：保留原名，並在資料夾內附帶 **`SOURCE.md`**（記錄來源網址、引入日期、授權與有無微調）與原 `LICENSE`。
- **可見度與平放總庫分流**：
  - `CapaRepo/skills/<skill>/`（Public）：經明確指定公開且適合公開的技能（平放，不依 bundle 建子目錄）。
  - `KnowRepo/private-skills/<skill>/`（Private）：個人私有技能（例如 `eso-writing`）或公司內部機密技能（平放）。
  - **套件資料夾**：必須一起使用、會互相引用的一組 Skill，可放在同一層資料夾 `<套件>/<skill>/`，並附一份 `README.md` 說明整套。只多這一層，資料夾本身不放 `SKILL.md`。它不是分組，分組仍看 `bundles.json`，掛載時每支各自連結。
  - `CapaRepo/.local-skills/<skill>/`（Local External Cache，不進 Git）：透過面板從外部 GitHub 連結展開安裝的試用技能，來源紀錄在 `external-skills.json`，可隨時升格收錄進 Public／Private Repo。
  - 分組統一由 `bundles.json` 管理（公版預設在 `CapaRepo/bundles.json`，個人調整在 `KnowRepo/private-config/bundles.json` 或本機 `.local-bundles.json`）。
- **`CapaRepo` 嚴禁包含**：個人機密、本機絕對路徑、私人專案名稱與清單、公司內部規則、私人語料或私人 Skills。
- 本機路徑（`PRIVATE_REPO_DIR`、`KNOWLEDGE_DIR`）統一放進未進 Git 的 `.local.env`。
- Public Skill 若支援串接知識庫：
  - 必備通用規格與範本放在該 Skill 自己的 `references/` 內，確保可獨立分享。
  - 知識庫路徑必須以 `KNOWLEDGE_DIR` 為**可選參數**；若未設定，Skill 必須能優雅降級（跳過知識庫查詢，或輸出至當前目錄）。
  - 若 Skill 強相依於個人私有語料或心法，應直接歸類為 Private Skill。

## Skill 尋找、安裝與自動歸位規範（所有 Agent 自動遵守）

當使用者要求「尋找並安裝某個方面的 Skill」或「建立新 Skill」時，任何 Agent（Codex / Claude Code / Gemini CLI / Antigravity）**必須**依以下 4 步自動歸位，避免 Skill 四散且不同步：

1. **禁止散裝至單一工具全域目錄**：
   - 除非使用者明確指定，否則**不要**直接把新 Skill 塞進 `~/.codex/skills/`、`~/.claude/skills/` 或 `~/.gemini/skills/`。
   - 只讀取 `.capa/.local.env` 或 `CapaRepo/.local.env` 的必要目錄欄位。純公版未設定時，以讀到本檔的總庫為公庫根目錄。沒有私人庫時，不把私人技能或知識改存到公庫。
2. **先判定來源及可見度，再選 Bundle**。在建立草稿、初始化目錄或調整分組前，依序處理：
   - **先查重**。核對私庫、公庫及本機快取。更新既有 Skill 時修改原主檔，不因預設值遷移或另建同名副本。多個來源同名且目標不明時先問。載入優先順序只用於查找。
   - **新建自製 Skill，未明確指定公開**。只要已設定且可用的 `PRIVATE_REPO_DIR`，直接建立於 `${PRIVATE_REPO_DIR}/private-skills/<skill-name>/`，只更新 `${PRIVATE_REPO_DIR}/private-config/bundles.json`。即使內容通用、已去識別化、要給多個 AI 使用或要求所有專案掛載，仍預設私人。無須再詢問可見度。
   - **私庫未設定或無法使用**。缺少設定時先確認私人落點或是否允許公開。已設定但失效、無權限或來源衝突時，先處理缺口。不得自動改存公庫、公版分組、工具全域目錄或快取。
   - **明確指定公開**。只有使用者明確要求公開收錄或指定公庫 `CapaRepo/skills/`，並確認內容符合上方分流及專案保密規則時，才將新技能放入 `${CAPA_REPO_DIR}/skills/<skill-name>/`。個人掛載使用個人分組，指定公版預設才改公版 `bundles.json`。公開收錄不授權推送或對外發布。
   - **外部技能**。試用沿用 `.local-skills/` 與來源清單，正式收錄依指定可見度與授權處理。不可將私人內容寫入公開來源清單。
   - **獨立確認掛載範圍**。Bundle 決定哪些專案載入，與檔案可見度分開。個人分組整份優先，保留現有選擇。若歸屬不明，只詢問分組，不變更已確定的可見度。
3. **套用命名與衛生標準**：
   - **自製 Skill**：資料夾名與 `SKILL.md` 的 `name` 保持一致，依上方命名原則選用前綴。
   - **外部引入 Skill**：保留原名、附帶 `SOURCE.md`（記錄來源網址、安裝日期、授權與有無微調）並保留原 `LICENSE`。
   - **清理雜檔**：嚴禁將 `node_modules/`、`.git/`、`__pycache__/` 或巢狀重複的 Skill 目錄納入倉庫。
4. **即時同步生效**：
   - 若當前工作目錄為已掛載 CapaRepo 的專案（存在 `.capa/linked-manifest.txt`），安裝後依該專案既有 Bundles 重跑一次 `setup_links.py`（或提示使用者於專案掛載管理面板勾選對應 Bundle），同步四種工具。檢查 manifest、三組連結與受管實體副本。未選該組或尚未重開對話時如實說明。

掛載時另讀[專案掛載與同步](mounts.md)，只處理授權範圍。
