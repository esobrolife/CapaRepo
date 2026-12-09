# 通用核心規則（Base Rules）

本文件為所有專案通用的核心工作規範，適用於 **Codex**、**Antigravity (agy)** 與 **Claude Code**。

---

## 1. 多 Agent 共通與單一真相來源（SSOT）

- 規則以 `AGENTS.md` 與 `docs/rules/` 為唯一主檔。
- `CLAUDE.md` 僅使用 `@AGENTS.md` 引入，避免維護兩份重複規則。
- 新增或修改通用規則時，只需更新 `docs/rules/base.md`（或對應模組規則檔）。

---

## 2. 混合啟動原則（Home Repo Pattern 改進版）

- **日常開發（90% 時間）**：直接在各專案目錄內啟動 Agent，維持獨立的 Session 歷史、自動記憶與 Sandbox 邊界。
- **跨專案任務（10% 時間）**：僅在需要同時修改多個專案時，才從 `CapaRepo` 啟動，並明確授權目標專案目錄（例如 `--add-dir`）。

---

## 3. 專案層級掛載與 Git 清潔原則（方案 B）

- 不將專案相關規則寫入全域設定檔，避免不同性質的專案互相干擾。
- 使用 `scripts/setup_links.py`（或雙擊 `開啟專案掛載管理.command` / `.bat`）依 **Bundles（多選套件）** 將規則與 Skills 軟連結進目標專案：
  - **`default`（預設必含）**：掛載通用規則 `base.md`、`.capa/.local.env` 與 `default/` 通用 Skills（公開＋私人）。
  - **領域／情境 Bundles（按需多選）**：例如 `company`（額外掛載 `company.md` 與 `company/` 技能）、`marketing`、`blender`、`photo` 等；只為有需求的專案勾選，避免載入無關領域 Skill 浪費 Token 或誤觸發。
  - Private Repo 採自動對稱支援：若 `KnowRepo/private-skills/<bundle>/` 存在同名資料夾則一併掛載，無須預建空目錄。
- 所有掛載至專案的軟連結路徑一律寫入該專案的 **`.git/info/exclude`**，**禁止修改目標專案原本的 `.gitignore`**，確保專案 `git status` 乾淨。
- 若目標專案已存在 `AGENTS.md` 或 `CLAUDE.md`，**絕不覆蓋原檔**。

---

## 4. Public / Private 分流、Skill 命名與鬆耦合原則

- **自製 vs 外部引入 Skill 規範（不增加資料夾層級，直接依檔名與檔案標記）**：
  - **自製 Skill**：統一加上 **`eso-` 前綴**（例如 `eso-knowledge-author`、`eso-writing`），避免與第三方撞名並方便搜尋。
  - **外部引入 Skill**：保留原名，並在資料夾內附帶 **`SOURCE.md`**（記錄來源網址、引入日期、授權與有無微調）與原 `LICENSE`。
- **可見度分流**：
  - `CapaRepo/skills/<bundle>/`（Public）：可公開分享的自製與外部技能。
  - `KnowRepo/private-skills/<bundle>/`（Private）：個人私有技能（例如 `eso-writing`）或公司內部機密技能。
- **`CapaRepo` 嚴禁包含**：個人機密、本機絕對路徑、私人專案名稱與清單、公司內部規則、私人語料或私人 Skills。
- 本機路徑（`PRIVATE_REPO_DIR`、`KNOWLEDGE_DIR`）統一放進未進 Git 的 `.local.env`。
- Public Skill 若支援串接知識庫：
  - 必備通用規格與範本放在該 Skill 自己的 `references/` 內，確保可獨立分享。
  - 知識庫路徑必須以 `KNOWLEDGE_DIR` 為**可選參數**；若未設定，Skill 必須能優雅降級（跳過知識庫查詢，或輸出至當前目錄）。
  - 若 Skill 強相依於個人私有語料或心法，應直接歸類為 Private Skill。

---

## 5. 知識庫產出與閱讀規範（所有 Agent 自動遵守）

當使用者與任何 Agent 討論完知識、研究報告、技術筆記或試算分析，並決定寫入知識庫時，Agent **必須**遵守以下規範（無須使用者重複提醒）：

### 5.1 資料夾分類（簡化版 PARA）
- `00-inbox/`：尚未歸類的靈感、剪藏、草稿
- `10-areas/`：長期持續累積的領域主題（如 `finance/`、`ios/`、`ai-agents/`）
- `20-projects/`：有明確終點的專案相關筆記
- `30-resources/`：外部參考資料、文章摘要、方法論指南
- `40-archive/`：已完成或過時的封存筆記

### 5.2 雙檔並存結構（人機雙棲）
每篇知識獨立成一個語意化小寫連字號資料夾（例如 `30-resources/home-repo-pattern/`），內含：
1. **`note.md`**（給 AI 快速檢索與維護的主檔）：
   - 檔頭必須包含標準 YAML Frontmatter（`visibility` 預設一律為 `private`，避免誤公開）：
     ```yaml
     ---
     title: 標題
     category: 30-resources
     tags: [tag1, tag2]
     updated: YYYY-MM-DD
     summary: 一句話摘要（會顯示在總覽卡片與 AI 索引中）
     interactive: false
     visibility: private
     ---
     ```
2. **`index.html`**（給人類舒適閱讀的互動網頁）：
   - 必須套用知識庫共用樣式 `shared/reader.css` 與共用腳本 `shared/reader.js`（依目錄深度使用正確相對路徑，例如 `../../shared/reader.css`）。
   - 頂部必須提供「← 返回知識庫總覽」連結（指向根目錄 `index.html`）。
3. **`assets/`**（選用）：
   - 存放該篇知識使用的圖片（PNG/JPG/WebP/SVG）或原始資料檔，HTML 以相對路徑 `./assets/...` 引用。

### 5.3 圖文、圖表與互動要求
- **圖文搭配**：有適合的圖檔或架構圖時直接嵌入 `assets/` 圖片或乾淨的 SVG，不只以純文字畫圖。
- **數據視覺化**：有統計數據或比較結論時，優先使用本地版 Chart.js（`shared/vendor/chart.umd.min.js`）製作圖表，搭配結構化表格與列表，確保 **100% 離線可瀏覽**。
- **互動元件**：遇到適合參數試算或情境模擬的主題（例如 EPS × PE 試算股價、報酬率試算、方案比較），主動在 `index.html` 加入原生 HTML/JS 互動元件（如 `<input type="range">` 滑桿即時連動計算結果），並於 Frontmatter 標記 `interactive: true`。

### 5.4 自動更新總覽入口、公開同步與漸進式揭露
- 每次新增、修改、搬移或刪除知識後，Agent **必須執行**：
  ```bash
  python3 "${KNOWLEDGE_DIR}/scripts/build-index.py"
  python3 "${KNOWLEDGE_DIR}/scripts/export-public.py"
  ```
  以自動同步更新總覽入口資料 `manifest.js`、純文字索引 `_index.md`，以及將標記 `visibility: public` 的知識同步至 `CapaRepo/knowledge/`。
- 使用者亦可在瀏覽器透過 `開啟知識庫.command` 打開總覽頁，直接點擊卡片上的「公開／私人」開關一鍵切換並自動同步。
- **漸進式檢索**：日常寫程式不預設載入整個知識庫；需要查詢知識時，先讀 `${KNOWLEDGE_DIR}/_index.md` 定位，再只讀取需要的 `note.md`。

---

## 6. 一致的產出紀律

- 當與使用者討論並定案新的 **知識、Skill 或 Rule** 時，任何 Agent 都必須直接依照上述結構、Public/Private 分流與格式進行產出或修改，並完成對應的索引或連結更新。
