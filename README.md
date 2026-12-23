# CapaRepo

> 📚 **線上閱讀公開知識庫**：[https://esobrolife.github.io/CapaRepo/knowledge/](https://esobrolife.github.io/CapaRepo/knowledge/)

基於 **Home Repo Pattern 改進版（混合架構）** 的個人公開共用設定、Skills／Bundles 與 Plugins 管理系統，支援 **Codex**、**Claude Code**、**Gemini CLI** 與 **Antigravity (agy)**，並支援 **macOS / Windows / Linux** 跨平台運作。

---

## Product Studio

[使用手冊](docs/product-studio/README.md) · [互動式指令選擇器](docs/product-studio/index.html) · [AI 維護指南](docs/product-studio/maintenance.md)

已配置對應私人分組時，使用 `$product-studio new` 加上目標即可開始。只需規劃時改用 `plan`。

## 讓新專案讀到共用規則

開啟「專案掛載管理」→「專案掛載」→「AI 自動讀取 CapaRepo 規則」，確認工具的指令檔路徑後按「啟用自動讀取」，再開新對話。下載及開啟面板不會自行修改 AI 設定。入口會指示助手在新專案讀取 [通用規則](docs/rules/base.md) 和 [編碼慣例](docs/coding-standards.md)，即使專案尚未掛載也適用。建立技能或寫入知識前再核對最新歸位規則。

| 工具 | 預設使用者指令檔 |
| --- | --- |
| [Codex](https://developers.openai.com/codex/guides/agents-md/) | `~/.codex/AGENTS.md`，支援 `CODEX_HOME` |
| [Claude Code](https://code.claude.com/docs/en/memory) | `~/.claude/CLAUDE.md`，支援 `CLAUDE_CONFIG_DIR` |
| [Gemini CLI](https://google-gemini.github.io/gemini-cli/docs/cli/gemini-md.html) 與 [Antigravity](https://antigravity.google/docs/rules/) | 共用 `~/.gemini/GEMINI.md`，一次啟用或停用 |

面板會同時列出預設目錄、環境變數指定的設定目錄，以及家目錄第一層以 `.codex`、`.claude` 或 `.gemini` 加上連字號、底線、句點或空格區分的設定檔目錄（例如 `.codex-work`、`.claude_personal`、`.gemini.dev`）。重新整理即可偵測新增的目錄。每個入口獨立啟停，不會掃描子目錄或跟隨目錄連結。請核對各工具實際使用的設定目錄。

每個入口只附加一段帶標記的讀取指令，總庫需保持可讀。移動總庫後在新位置開面板更新路徑。按「停用自動讀取」只會移除這段指令，規則檔、Skills 和既有專案掛載都會保留。手改過的區塊須先核對。面板狀態表示本機入口已設定，工具的自訂檔名、優先指令、讀取限制與工作區授權仍會影響實際載入。可在全新專案詢問「你讀到哪份 CapaRepo 規則？自製技能要放哪裡？」並核對實際讀檔紀錄。

**自製 Skill 預設私人**。設定 KnowRepo 後，新技能先存入 `KnowRepo/private-skills/`，分組只更新個人設定。加入個人 `default` 就能跨專案掛載，無須公開。只有明確指定公開且符合保密規則，才放入 `CapaRepo/skills/`。既有技能更新沿用原主檔。詳見[技能分流規則](docs/rules/skills.md)。

私人自製 Skill 若依使用者指定採用其他名稱，可在 `SKILL.md` 的 YAML `metadata` 下標示 `origin: custom`，讓面板辨識為自製。附有 `SOURCE.md` 的來源紀錄優先，外部快取與公版命名規則維持原狀。

要使用技能選單或公司補充規則，仍依專案選擇掛載。通用分組含 [eso-architect](skills/eso-architect/SKILL.md)，可用於系統設計、辨識過度設計與交付風險。已自訂分組時請核對個人設定。知識頁由 [eso-knowledge-author](skills/eso-knowledge-author/SKILL.md) 製作，新增預設私人。

## 核心特色

- **專案級掛載、零污染 Git**：維持 Codex（`.agents/skills/`）、Claude Code（`.claude/skills/`）、Gemini CLI（`.gemini/skills/`）的軟連結（symlink）掛載，並針對 Antigravity（`agy`）於 `.agent/skills/` 採跨平台受管實體同步（macOS APFS CoW Clone／Linux Reflink／Windows 複製，附 `.capa-managed` 防誤刪與指紋差量更新），避開 `agy` 拒讀外部 symlink 的邊界限制；全數只寫入目標專案的 `.git/info/exclude`，絕不修改 `.gitignore` 也不覆蓋既有 `AGENTS.md`。
- **平放 Skill 總庫 ＋ `bundles.json` 單一分組來源**：檔案存放與邏輯分組徹底解耦，同一支 Skill 可跨多個 Bundle 複用，不會出現目錄與介面不同步的問題。
- **外部 GitHub Skill 展開、更新與升格**：貼上任一 GitHub Repo URL（含子路徑）即可展開所有 `SKILL.md` 預覽並勾選安裝至本機外部快取區（`.local-skills/`，不進 Git）；支援子路徑精準比對上游新版一鍵更新，常用時一鍵升格收錄至 Repo 並自動產生 `SOURCE.md`。
- **單筆與全部更新**：按「全部更新」可一次確認所有檢查到的新版。成功更新後統一同步掛載，依儲存庫各自 commit、push 到目前分支的追蹤上游。訊息只列出收錄或上次更新日期 → 本次更新日期，相同日期組合合併。外部快取只提交已版控的來源清單。忽略檔若與更新後的檔案內容完全相同可正常更新。更新會覆蓋或移除本機檔案、目標有未提交變更或分支尚未同步時會略過，推送失敗會保留本機提交並顯示結果。
- **三家工具原生 Plugins 管理**：透過 `claude plugin`、`agy plugin`、`codex plugin` 官方 CLI（及 `~/.codex/config.toml` 原子更新）在同一頁集中管理各工具 Plugins，不改寫內部資料庫、零衝突。
- **純 `CapaRepo` 獨立開箱 ＋ `KnowRepo` 無痛升級**：沒有私人知識庫也能獨立運作（本機清單自動存於 `.local-*.json`，絕不進 Public Git）；日後補建 `KnowRepo` 並設定 `.local.env` 時，既有本機設定會**自動合併繼承並備份**，不遺失任何資料。
- **本機專案批次掃描與舊 Skills 一鍵整理**：剛 clone 下來可選開發總目錄自動掃描所有 Git 專案批次加入；內建「🧹 整理本機 Skills」盤點五大工具全域目錄與專案內舊副本，**自動保護專案 Git 版控 Skills（如 BMAD）**、區分獨立 Skill 與已由 Plugin 提供的舊副本，重複項一鍵安全移至垃圾桶（絕不永久刪除）。
- **自動化規範檢查（CI）**：內建 `scripts/validate_repo.py` 與 GitHub Actions，防止誤推私密檔、本機絕對路徑、`node_modules` 或缺漏 `SOURCE.md`。

---

## 介面預覽

雙擊根目錄的 **`開啟專案掛載管理.command`**（macOS）或 **`開啟專案掛載管理.bat`**（Windows）即可開啟本機管理面板（預設 `http://127.0.0.1:8766`，重複開啟會自動平滑重啟舊服務）：

### 1. 專案掛載（`🔗 專案掛載`）
免打指令，除了單筆新增，也可點 **「🔎 掃描母資料夾加入專案」** 一次找出開發總目錄下的 Git 專案批次納管（首次空清單時畫面會顯示 3 步驟新手引導卡）。左側為各專案多選 **Skill Bundles** 並撥動開關即完成 Link／Unlink；右側 **「🧩 可用 Skills」** 精簡側欄支援按 `/` 快搜 Skill 或 Bundle、一鍵展開／收合全部與點擊直開詳情視窗；頂部偵測到待整理舊 Skills 時會出現提醒橫幅，右上角可直接點 **「📚 公開知識庫」** 離線閱讀本機公開知識：

![CapaRepo 專案掛載管理面板](docs/screenshots/project-hub.png)

### 2. 盤點與整理本機舊 Skills（`🧹 整理本機 Skills`）
掃描五大工具全域目錄（`~/.codex/skills`、`~/.claude/skills`、`~/.gemini/skills`、`~/.gemini/config/skills`、`~/.agents/skills`）與已加入專案的本地 Skills 目錄（自動略過本系統已管理的 symlink，並**自動保護專案內 Git 已版控的團隊／框架 Skills**如 BMAD，絕不誤刪誤搬），依性質分頁整理：
- **🔁 與總庫重複**：已被 `CapaRepo`／`KnowRepo`／`.local-skills` 納管的舊副本，可批次安全清理（symlink 只解除捷徑、實體資料夾一律移至系統垃圾桶／`~/.capa-trash` 備份區，絕不永久刪除）。
- **📥 本機獨有**：僅列出純粹的獨立本機 Skills（區分「🌐 全域散落」與「📁 專案本地」，預設不自動全選），一鍵匯入 `.local-skills/` 後立即出現在總庫與 Bundles 看板。
- **⚡ Plugin 相關**：遞迴比對三家工具已啟用的 Plugins——若本機散落副本已由 Plugin 提供，歸類為「交由 Plugin 管理（可安全清理舊副本，不混入獨立 Skill）」；若總庫內 Skill 與 Plugin 同名，提供快速跳轉至總庫詳情或 Plugins 管理頁擇一保留。

![盤點與整理本機舊 Skills](docs/screenshots/local-audit-dialog.png)

### 3. Skills 與 Bundles 拖拉管理（`🧩 Skills 與 Bundles`）
- **左欄（Skill 總庫）**：預設**精簡清單**（一頁一次瀏覽 12+ 支 Skill），可一鍵切換 **☰ 精簡／▤ 詳細** 與 **⤢ 全寬多欄展開**（按 `Esc` 回雙欄）；支援按 `/` 快速搜尋名稱／描述／Bundle、來源、「🛠️ 自製」（含公開及私人自製技能）與「⬆️ 有新版」篩選、**A–Z／最近更新／依 Bundle 分組摺疊**，點擊任一 Skill 直接開啟整合詳情視窗（即時勾選所屬 Bundles、預覽 `SKILL.md`、更新、收錄或刪除）。
- **右欄（Bundles 看板）**：左欄拖進右側 Bundle 加入、Bundle 間拖曳搬移、拖出卡片外放開即移出（含防誤觸提示、`Esc` 取消與 Toast 復原）；點擊 Bundle 內 Skill 同樣開啟整合詳情視窗；刪除 Skill 時自動重刷所有已掛載專案，不留壞 symlink。

![Skills 與 Bundles 拖拉管理](docs/screenshots/skills-bundles-hub.png)

### 4. 三家工具原生 Plugins 管理（`🔌 Plugins 管理`）
在一處檢視與控制 **Claude Code**、**Antigravity (agy)** 與 **Codex** 各自的 Plugins 與 Marketplaces（支援三家統一 ON／OFF 開關、安裝、更新與移除；本機未安裝的工具會自動略過）：

![三家工具原生 Plugins 管理](docs/screenshots/plugins-hub.png)

### 5. 公開知識庫總覽頁（[線上預覽](https://esobrolife.github.io/CapaRepo/knowledge/) / 離線開啟 `knowledge/index.html`）
供對外分享與離線閱讀的純靜態知識庫入口，支援關鍵字搜尋、分類／標籤篩選與深淺色主題：

![公開知識庫總覽頁](docs/screenshots/knowledge-hub.png)

### 6. 私人知識庫（`KnowRepo`，選用搭配，雙擊 `開啟知識庫.command` / `.bat`）
若希望擁有自己的私有知識庫與私人 Skills（不進公開 `CapaRepo`），可依下方「3 分鐘快速上手」建立獨立的 Private Git Repo `KnowRepo`，透過本機 `.local.env` 鬆耦合串接：
* **人機雙棲**：每篇知識同時保存 `note.md`（給 AI 依 `_index.md` 快速檢索）與好閱讀的 `index.html`（內容形式完全自由，可搭配圖片、表格、圖表或互動試算）。
* **安全預設與一鍵公開**：所有筆記預設 `visibility: private`；在總覽頁點卡片右上角 **「🌐 公開 / 🔒 私人」** 即時同步公開篇目至本機 `CapaRepo/knowledge/`，確認後點右上角 **「☁️ 推送至 GitHub」**（會先顯示驗證帳號與目標倉庫防呆確認）一鍵發布。
* **私有資產獨立版控**：同步收納你的私人專案清單、個人 `bundles.json`、外部來源清單 `external-skills.json`（`private-config/`）與不公開的私人 Skills（`private-skills/`），掛載時與 `CapaRepo` 自動對稱整合。

![私人知識庫總覽頁](docs/screenshots/private-knowledge-hub.png)

---

## 目錄結構

```text
CapaRepo/
├── AGENTS.md                       # 共用入口規則主檔（SSOT）
├── CLAUDE.md                       # 以 @AGENTS.md 引入，避免重複維護
├── bundles.json                    # 公版預設 Skill Bundles 分組清單（SSOT）
├── .local.env.example              # 本機私有設定範本（複製為 .local.env，不進 Git）
├── 開啟專案掛載管理.command / .bat   # 雙擊即開的跨平台管理面板（免打指令）
├── docs/
│   ├── rules/base.md               # 通用核心規則（知識庫、平放總庫與 Bundles 規範）
│   ├── coding-standards.md         # 通用編碼慣例
│   ├── glossary.md                 # 術語表
│   └── screenshots/                # README 介面截圖
├── skills/                         # 平放的公開 Skill 總庫（每支 Skill 一個子目錄，分組看 bundles.json）
├── knowledge/                      # 公開知識庫同步區（開啟 index.html 可離線閱讀）
├── .github/workflows/validate.yml  # GitHub Actions 自動化規範檢查
└── scripts/
    ├── ai_rules.py                 # 使用者層級規則入口，支援啟用、檢視及停用
    ├── audit_checks.py            # 唯讀盤點本機檢查與觸發範圍
    ├── probe_check.py             # 隔離驗證指定檢查能否辨識正反例
    ├── check_implementation.py     # 在本機對 Git 暫存版本執行選定的檢查
    ├── check_feature.py            # 依基準核對地圖和候選版本的指定案例
    ├── check_test_cases.py         # 核對本輪 JUnit XML 中指定的測試案例
    ├── read_rules.py               # 唯讀核對總庫與專案掛載規則
    ├── capa_core.py                # 共用核心（設定自動遷移、平放掃描、bundles.json 與更新日期）
    ├── local_audit.py              # 母目錄專案批次掃描與本機舊 Skills 盤點／納管／安全清理
    ├── plugin_manager.py           # 三家工具官方 Plugin CLI 橋接模組（claude / agy / codex）
    ├── project-hub.py / .html      # 專案掛載、Skills／Bundles 與 Plugins 管理面板（port 8766）
    ├── setup_links.py              # 跨平台核心掛載腳本（symlink + agy .agent/skills 實體同步）
    ├── validate_repo.py            # 本機與 CI 規範驗證腳本
    └── setup-links.sh              # Shell 薄外殼
```

---

## 給新使用者的 3 分鐘快速上手

### 1. 直接開箱使用（不需建立私人知識庫也能用）
1. Clone 本儲存庫：
   ```bash
   git clone https://github.com/esobrolife/CapaRepo.git
   ```
2. 啟動管理面板：
   * **macOS**：雙擊 `開啟專案掛載管理.command`
   * **Windows**：雙擊 `開啟專案掛載管理.bat`
   * **Linux / 終端機**：`python3 scripts/project-hub.py`
3. 在「AI 自動讀取 CapaRepo 規則」中，為常用工具按「啟用自動讀取」。若只需要通用規則，開新對話即可。
4. 需要各專案的技能與補充規則時，依畫面 3 步驟完成收編與掛載。
   * **① 批次建立專案清單**：點 **「🔎 掃描母資料夾加入專案」** 選你的開發總目錄，自動找出全部 Git 專案（並標註內含多少本地 Skills），勾選一次加入。
   * **② 盤點與整理舊 Skills**：點 **「🧹 整理本機 Skills」** 盤點五大工具全域與已加入專案內的舊副本（自動保護專案 Git 已版控 Skills，並自動分離已由啟用中 Plugin 提供的舊副本）——重複項一鍵安全移至垃圾桶、獨立本機獨有項自主勾選納管至 `.local-skills/`。
   * **③ 勾選 Bundles 一鍵 Link**：在 **`🔗 專案掛載`** 為專案勾選 Bundles 並撥動開關至 **ON**；需要微調分組或管理三家工具 Plugins 時，切到 **`🧩 Skills 與 Bundles`** 或 **`🔌 Plugins 管理`** 即可。
   * *(本機清單預設存於未版控的 `.local-projects.json`、`.local-bundles.json`、`.local-external-skills.json`，絕不會混入 Public Git。)*

> **使用小提醒**：只要在面板進行「掛載／切換 Bundle、增刪 Skill、或 Plugin ON／OFF 開關」，回到對應 Coding Agent **開一個新 Session** 即可完整生效。

### 2. 想建立屬於自己的 Private 知識庫（`KnowRepo`）？
如果你想搭配獨立的私有互動知識庫並將專案清單／個人 Bundles 納入私人版控（既有的 `.local-*.json` 會在接上後自動合併繼承，不會遺失設定）：

1. 在 `CapaRepo` 目錄下啟動你的 Coding Agent（Codex / agy / Claude Code）。
2. 直接貼上以下提示詞給 Agent：
   > 請閱讀 `docs/rules/base.md` 與 `knowledge/30-resources/capa-system-guide/note.md`，幫我在 `CapaRepo` 同層建立一個獨立的 Private Git Repo `KnowRepo`（含互動閱讀入口 `index.html`、`shared/` 樣式與本地 Chart.js、`scripts/build-index.py`、`export-public.py`、`serve.py`、啟動檔與 `private-config/`、`private-skills/`），並幫我設定好本機的 `CapaRepo/.local.env`。

---

## 照片工具的本機設定

`photo-grader` 會從 `PATH` 尋找 `rawtherapee-cli`。若要指定執行檔或照片目錄，可將技能目錄中的 `config.example.toml` 複製為 `config.toml` 後修改。已有個人設定時請保留原檔。

`photo-grader` 與 `photo-toolkit` 各自的 `config.toml` 和共用的 `skills/config.toml` 僅供本機使用。公版只收錄範本。

## 終端機掛載與驗證指令（選用）

若習慣用 CLI 操作，也可直接呼叫 `setup_links.py` 與 `validate_repo.py`：

```bash
# 唯讀檢視入口，按需針對 codex、claude、gemini 或 all 啟用及停用
python3 scripts/ai_rules.py status
# 多組設定可指定 status 末尾列出的 ID，例如 codex:.codex-work。codex 本身依 CODEX_HOME 選定。
python3 scripts/ai_rules.py enable codex
# 若要撤回，執行 python3 scripts/ai_rules.py disable codex

# 唯讀核對規則，未掛載的專案也可用
python3 -B scripts/read_rules.py /path/to/your-project

# 預設只掛載 default bundle
python3 scripts/setup_links.py link /path/to/your-project

# 多選領域 bundles（以逗號分隔，default 自動包含）
python3 scripts/setup_links.py link /path/to/your-project default,marketing,blender

# 公司專案（額外掛載 company 規則與技能）
python3 scripts/setup_links.py link /path/to/company-project company

# 檢視狀態 / 全部重同步 / 乾淨移除
python3 scripts/setup_links.py status /path/to/your-project
python3 scripts/setup_links.py resync-all
python3 scripts/setup_links.py unlink /path/to/your-project

# 本機執行 CI 規範檢查
python3 scripts/validate_repo.py
```

### 本機提交前檢查

先依[共通審查標準](docs/development-checks.md)找出高代價缺口。用 `python3 -B scripts/read_rules.py <專案目錄> --topic checks` 查閱。其他作業按需選用 `skills`、`mounts` 或 `knowledge`。需要讓 Git 自動攔截錯誤時，依[本機提交前檢查](docs/implementation-check.md)選定快速命令並單獨啟用。只檢查將提交的版本。專案設定留在本機，掛載共通規則不會啟用 Hook。

### 功能地圖與交付檢查

新功能先記預期操作，維護舊功能時補本次缺少的路徑。需要在本機或 CI 核對候選版本、地圖和必要案例時，見 [功能交付檢查](docs/feature-check.md)。這項檢查按專案選用，掛載規則不會安裝 Git hooks 或修改專案的 CI。

### 核對局部測試是否確實執行

執行器若只回報總數，可用 [check_test_cases.py](scripts/check_test_cases.py) 檢查本輪的 JUnit XML。先從測試定義取得預期的完整 `testcase name`，選用範圍內不重名的案例。以下 Bash 範例在目標專案內執行，`CAPA_ROOT` 指向總庫。請將檔名、篩選條件與案例名稱換成專案實際值。

```bash
set -o pipefail
node --test --test-reporter=junit --test-name-pattern='save|retry' tests/example.test.mjs |
  python3 -B "$CAPA_ROOT/scripts/check_test_cases.py" 'save once' 'retry after timeout'
```

工具只讀標準輸入，每個指定名稱須恰好通過一次。回傳 1 表示報告有失敗或錯誤，2 表示證據不足或輸入無效。執行器和檢查工具都成功，才能確認指定案例已通過。若框架使用非標準報告或案例重名，改用原生結果核對完整識別碼。無須為此新增測試框架。

## 跨專案任務啟動方式

日常開發請直接在各專案目錄內啟動 Agent；僅在需要跨專案協作時，才從 `CapaRepo` 啟動：

```bash
codex --add-dir ../project-a --add-dir ../project-b
claude --add-dir ../project-a --add-dir ../project-b
```
