# 通用核心規則（Base Rules）

本文件為所有專案通用的核心工作規範，適用於 **Codex**、**Antigravity (agy)**、**Gemini CLI** 與 **Claude Code**。

---

## 1. 多 Agent 共通與單一真相來源（SSOT）

- 規則以 `AGENTS.md` 與 `docs/rules/` 為唯一主檔。
- `CLAUDE.md` 僅使用 `@AGENTS.md` 引入，避免維護兩份重複規則。
- 新增或修改通用規則時，只需更新 `docs/rules/base.md`（或對應模組規則檔）。

### 跨專案讀取入口

使用者可在掛載管理面板的「AI 自動讀取 CapaRepo 規則」中，為各工具及各自的設定目錄獨立啟用或停用自動讀取。偵測到新目錄只列出入口，須經使用者選擇才寫入。停用只移除讀取指令，保留規則檔、Skills 和既有專案掛載。僅在本機使用者指令檔中保留總庫位置與讀取指令。專案設定、私人規則、憑證及技能內容不寫入全域檔。未掛載的新專案也可讀通用規則，只有已掛載的專案才套用該專案選取的補充規則。這不授權自動掛載、擴權或改寫專案檔案。

每次建立、引入或更新 Skill 及寫入知識庫前，先讀本檔最新的對應章節，再決定落點。可用 `python3 -B scripts/read_rules.py <目標專案>` 唯讀查核，或手動核對主檔與設定中的必要目錄欄位。不要執行環境設定檔。掛載失效或來源矛盾時，先定位正確主檔，勿退回工具的全域安裝預設或將私有資料暫放公開位置。

## 2. 混合啟動原則（Home Repo Pattern 改進版）

- **日常開發（90% 時間）**：直接在各專案目錄內啟動 Agent，維持獨立的 Session 歷史、自動記憶與 Sandbox 邊界。
- **跨專案任務（10% 時間）**：僅在需要同時修改多個專案時，才從 `CapaRepo` 啟動，並明確授權目標專案目錄（例如 `--add-dir`）。

---

## 3. 專案層級掛載與 Git 清潔原則（方案 B）

- 不將專案相關規則寫入全域設定檔，避免不同性質的專案互相干擾。
- 使用 `scripts/setup_links.py`（或雙擊 `開啟專案掛載管理.command` / `.bat`）依 **`bundles.json` 定義的 Bundles（多選套件）** 將規則與 Skills 掛載進目標專案：
  - **`default`（預設必含）**：掛載通用規則 `base.md`、`.capa/.local.env` 與 `default` bundle 的通用 Skills。
  - **領域／自訂 Bundles（按需多選）**：例如 `company`（額外掛載 `company.md`）、`marketing`、`blender`、`photo` 或個人自訂 Bundle；腳本會從平放總庫（`KnowRepo/private-skills/` → `CapaRepo/skills/` → `CapaRepo/.local-skills/`）依名稱掛載個別 Skill，避免載入無關領域 Skill 浪費 Token 或誤觸發：
    - **Codex / Claude Code / Gemini CLI**：維持軟連結（symlink）至 `.agents/skills/`、`.claude/skills/`、`.gemini/skills/`。
    - **Antigravity (`agy`)**：因 `agy` 掃描專案時會基於安全邊界略過指向專案外的 symlink，額外於 `.agent/skills/` 建立受 `.capa-managed` 標記管理的跨平台實體同步副本（macOS 優先 APFS CoW Clone、Linux 優先 Reflink、Windows／跨磁碟自動實體複製，並以指紋差量同步）。
- 所有掛載與同步至專案的路徑一律寫入該專案的 **`.git/info/exclude`**，**禁止修改目標專案原本的 `.gitignore`**，確保專案 `git status` 乾淨。
- 若目標專案已存在 `AGENTS.md` 或 `CLAUDE.md`，**絕不覆蓋原檔**。

---

## 4. Public / Private 分流、Skill 命名與鬆耦合原則

- **自製 vs 外部引入 Skill 規範（不增加資料夾層級，直接依檔名與檔案標記）**：
  - **自製 Skill**：統一加上 **`eso-` 前綴**（例如 `eso-knowledge-author`、`eso-writing`），避免與第三方撞名並方便搜尋。
  - **外部引入 Skill**：保留原名，並在資料夾內附帶 **`SOURCE.md`**（記錄來源網址、引入日期、授權與有無微調）與原 `LICENSE`。
- **可見度與平放總庫分流**：
  - `CapaRepo/skills/<skill>/`（Public）：可公開分享的自製與外部技能（平放，不建 bundle 子目錄）。
  - `KnowRepo/private-skills/<skill>/`（Private）：個人私有技能（例如 `eso-writing`）或公司內部機密技能（平放）。
  - `CapaRepo/.local-skills/<skill>/`（Local External Cache，不進 Git）：透過面板從外部 GitHub 連結展開安裝的試用技能，來源紀錄在 `external-skills.json`，可隨時升格收錄進 Public／Private Repo。
  - 分組統一由 `bundles.json` 管理（公版預設在 `CapaRepo/bundles.json`，個人調整在 `KnowRepo/private-config/bundles.json` 或本機 `.local-bundles.json`）。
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
- 每次新增、修改、搬移或刪除知識後，確認知識庫與公庫目錄均有效。匯出會重建目的分類目錄，先保護未保存的更動，必要時用全新隔離目錄預演。確認後執行下列命令。
  ```bash
  python3 "${KNOWLEDGE_DIR:?}/scripts/build-index.py" &&
  python3 "${KNOWLEDGE_DIR:?}/scripts/export-public.py" "${CAPA_REPO_DIR:?}/knowledge"
  ```
  核對總覽入口資料 `manifest.js`、純文字索引 `_index.md`，以及將標記 `visibility: public` 的知識同步至 `CapaRepo/knowledge/`。
- 使用者亦可在瀏覽器透過 `開啟知識庫.command` 打開總覽頁，直接點擊卡片上的「公開／私人」開關一鍵切換並自動同步。
- **漸進式檢索**：日常寫程式不預設載入整個知識庫；需要查詢知識時，先讀 `${KNOWLEDGE_DIR}/_index.md` 定位，再只讀取需要的 `note.md`。

---

## 6. Skill 尋找、安裝與自動歸位規範（所有 Agent 自動遵守）

當使用者要求「尋找並安裝某個方面的 Skill」或「建立新 Skill」時，任何 Agent（Codex / Claude Code / Gemini CLI / Antigravity）**必須**依以下 4 步自動歸位，避免 Skill 四散且不同步：

1. **禁止散裝至單一工具全域目錄**：
   - 除非使用者明確指定，否則**不要**直接把新 Skill 塞進 `~/.codex/skills/`、`~/.claude/skills/` 或 `~/.gemini/skills/`。
   - 只讀取 `.capa/.local.env` 或 `CapaRepo/.local.env` 的必要目錄欄位。純公版未設定時，以讀到本檔的總庫為公庫根目錄。沒有私人庫時，不把私人技能或知識改存到公庫。
2. **自動判斷落點（平放總庫 ＋ `bundles.json` 分組）**：
   - **公開可分享的外部／自製 Skill** → 放入 `${CAPA_REPO_DIR}/skills/<skill-name>/`，並依領域加入 `bundles.json` 對應的 Bundle（公版預設加入 `${CAPA_REPO_DIR}/bundles.json`，個人使用加入個人 `bundles.json`）。
   - **含個人私密語料、個人風格或公司機密的 Skill** → 放入 `${PRIVATE_REPO_DIR}/private-skills/<skill-name>/`，並加入 `${PRIVATE_REPO_DIR}/private-config/bundles.json` 對應的 Bundle。
   - **僅本機試用的外部 Skill** → 可直接於專案掛載管理面板「🧩 Skills 與 Bundles → ➕ 從 GitHub 匯入」裝入 `.local-skills/<skill-name>/`（不進 Git）。
   - 安裝或更新前查重三層來源，修改主檔，保留原有變更。個人分組檔存在時會優先於公版整份生效，分開核對公版與實際生效的分組，勿用公版覆寫個人選擇。
   - 若歸屬哪個 Bundle 不明確，先簡短向使用者確認一次再更新 `bundles.json`。
3. **套用命名與衛生標準**：
   - **自製 Skill**：資料夾名與 `SKILL.md` 的 `name` 一律加 `eso-` 前綴。
   - **外部引入 Skill**：保留原名、附帶 `SOURCE.md`（記錄來源網址、安裝日期、授權與有無微調）並保留原 `LICENSE`。
   - **清理雜檔**：嚴禁將 `node_modules/`、`.git/`、`__pycache__/` 或巢狀重複的 Skill 目錄納入倉庫。
4. **即時同步生效**：
   - 若當前工作目錄為已掛載 CapaRepo 的專案（存在 `.capa/linked-manifest.txt`），安裝後依該專案既有 Bundles 重跑一次 `setup_links.py`（或提示使用者於專案掛載管理面板勾選對應 Bundle），同步四種工具。檢查 manifest、三組連結與受管實體副本。未選該組或尚未重開對話時如實說明。

---

## 7. 一致的產出紀律

- 當與使用者討論並定案新的 **知識、Skill 或 Rule** 時，任何 Agent 都必須直接依照上述結構、Public/Private 分流與格式進行產出或修改，並完成對應的索引或連結更新。
