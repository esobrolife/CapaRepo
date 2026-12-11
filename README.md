# CapaRepo

> 📚 **線上閱讀公開知識庫**：[https://esobrolife.github.io/CapaRepo/knowledge/](https://esobrolife.github.io/CapaRepo/knowledge/)

基於 **Home Repo Pattern 改進版（混合架構）** 的個人公開共用設定與 Skills 儲存庫，支援 **Codex**、**Antigravity (agy)** 與 **Claude Code**，並支援 **macOS / Windows / Linux** 跨平台運作。

## 介面預覽

### 1. 專案掛載、Skills／Bundles 與 Plugins 管理面板（雙擊 `開啟專案掛載管理.command` / `.bat`）
免打指令，直接在瀏覽器完成四件事：
* **專案掛載**：選擇專案資料夾、按領域多選 **Skill Bundles**，撥動開關即自動軟連結至三家 Coding Agent（只寫入 `.git/info/exclude`，不污染 `.gitignore`），並可直接點擊右上角 **「📚 公開知識庫」** 離線閱讀公開知識。
* **外部 Skill 匯入、檢查更新與升格**：在 **「🧩 Skills 與 Bundles」** 分頁貼上任一 GitHub Repo 連結即可自動展開所有 `SKILL.md` 預覽並勾選安裝至本機外部快取區（`.local-skills/`，不進 Git）；支援子路徑精準比對上游新版一鍵更新，常用時一鍵 **「⬆️ 收錄至 Repo」** 自動補齊 `SOURCE.md`。
* **視覺化拖拉管理 Bundles**：左欄總庫拖進右側 Bundle 加入、Bundle 間拖曳搬移、拖出卡片外移出（支援復原），刪除 Skill 時自動重刷所有已掛載專案、不留壞連結。
* **三家工具原生 Plugins 管理**：在 **「🔌 Plugins 管理」** 分頁直接呼叫 `claude plugin`、`agy plugin`、`codex plugin` 官方 CLI 檢視、啟用／停用、安裝、更新與移除（不改寫工具內部資料庫，零衝突）。

![CapaRepo 專案掛載管理面板](docs/screenshots/project-hub.png)

### 2. 公開知識庫總覽頁（[線上預覽](https://esobrolife.github.io/CapaRepo/knowledge/) / 離線開啟 `knowledge/index.html`）
供對外分享與離線閱讀的純靜態知識庫入口，支援關鍵字搜尋、分類／標籤篩選與深淺色主題：

![公開知識庫總覽頁](docs/screenshots/knowledge-hub.png)

### 3. 私人知識庫（`KnowRepo`，選用搭配，雙擊 `開啟知識庫.command` / `.bat`）
若希望擁有自己的私有知識庫與私人 Skills（不進公開 `CapaRepo`），可依下方「3 分鐘快速上手」建立獨立的 Private Git Repo `KnowRepo`，透過本機 `.local.env` 鬆耦合串接：
* **人機雙棲**：每篇知識同時保存 `note.md`（給 AI 依 `_index.md` 快速檢索）與好閱讀的 `index.html`（內容形式完全自由，可搭配圖片、表格、圖表或互動試算）。
* **安全預設與一鍵公開**：所有筆記預設 `visibility: private`；在總覽頁點卡片右上角 **「🌐 公開 / 🔒 私人」** 即時同步公開篇目至本機 `CapaRepo/knowledge/`，確認後點右上角 **「☁️ 推送至 GitHub」**（會先顯示驗證帳號與目標倉庫防呆確認）一鍵發布。
* **私有資產獨立版控**：同步收納你的私人專案清單（`private-config/`）與不公開的私人 Skills（`private-skills/`），掛載時與 `CapaRepo` 自動對稱整合。

![私人知識庫總覽頁](docs/screenshots/private-knowledge-hub.png)

## 目錄結構

```text
CapaRepo/
├── AGENTS.md                       # 共用入口規則主檔（SSOT）
├── CLAUDE.md                       # 以 @AGENTS.md 引入，避免重複維護
├── bundles.json                    # 公版預設 Skill Bundles 分組清單（SSOT）
├── .local.env.example              # 本機私有設定範本（複製為 .local.env，不進 Git）
├── 開啟專案掛載管理.command / .bat   # 雙擊即開的跨平台專案掛載與 Skills 管理面板（免打指令）
├── docs/
│   ├── rules/base.md               # 通用核心規則（知識庫、平放總庫與 Bundles 規範）
│   ├── coding-standards.md         # 通用編碼慣例
│   └── glossary.md                 # 術語表
├── skills/                         # 平放的公開 Skill 總庫（每支 Skill 一個子目錄，分組看 bundles.json）
├── knowledge/                      # 公開知識庫同步區（開啟 index.html 可離線閱讀）
└── scripts/
    ├── capa_core.py                # 共用核心（設定自動遷移、平放掃描、bundles.json 解析）
    ├── plugin_manager.py           # 三家工具官方 Plugin CLI 橋接模組（claude / agy / codex）
    ├── project-hub.py / .html      # 專案掛載、Skills／Bundles 與 Plugins 管理面板（port 8766）
    ├── setup_links.py              # 跨平台核心掛載腳本（依 bundles.json 展開建 symlink）
    ├── validate_repo.py            # 本機與 GitHub Actions CI 規範驗證腳本
    └── setup-links.sh              # Shell 薄外殼
```

---

## 給新使用者的 3 分鐘快速上手

### 1. 直接開箱使用（不需建立私人知識庫也能用）
1. Clone 本儲存庫：
   ```bash
   git clone https://github.com/esobrolife/CapaRepo.git
   ```
2. 啟動專案掛載管理面板：
   * **macOS**：雙擊 `開啟專案掛載管理.command`
   * **Windows**：雙擊 `開啟專案掛載管理.bat`
   * **Linux / 終端機**：`python3 scripts/project-hub.py`
3. 在瀏覽器點 **「📂 選擇資料夾」** 加入你的專案、勾選需要的 **Bundles**（`default`、`marketing`、`blender`、`photo` 等），撥動 **Link** 開關即可完成掛載（只寫入目標專案的 `.git/info/exclude`，絕不污染 `.gitignore`，也不覆蓋既有的 `AGENTS.md`）。

### 2. 想建立屬於自己的 Private 知識庫（`KnowRepo`）？
如果你想擁有跟本架構配套的「私人互動式知識庫（支援圖文、Chart.js 數據圖表、互動試算滑桿、一鍵切換公開／私人同步至 `CapaRepo/knowledge/`）」：

1. 在 `CapaRepo` 目錄下啟動你的 Coding Agent（Codex / agy / Claude Code）。
2. 直接貼上以下提示詞給 Agent：
   > 請閱讀 `docs/rules/base.md` 與 `knowledge/30-resources/capa-system-guide/note.md`，幫我在 `CapaRepo` 同層建立一個獨立的 Private Git Repo `KnowRepo`（含互動閱讀入口 `index.html`、`shared/` 樣式與本地 Chart.js、`scripts/build-index.py`、`export-public.py`、`serve.py`、啟動檔與 `private-config/`、`private-skills/`），並幫我設定好本機的 `CapaRepo/.local.env`。

---

## 終端機掛載指令（選用）

若習慣用 CLI 操作，也可直接呼叫 `setup_links.py`：

```bash
# 預設只掛載 default bundle
python3 scripts/setup_links.py link /path/to/your-project

# 多選領域 bundles（以逗號分隔，default 自動包含）
python3 scripts/setup_links.py link /path/to/your-project default,marketing,blender

# 公司專案（額外掛載 company 規則與技能）
python3 scripts/setup_links.py link /path/to/company-project company

# 檢視狀態 / 乾淨移除
python3 scripts/setup_links.py status /path/to/your-project
python3 scripts/setup_links.py unlink /path/to/your-project
```

## 跨專案任務啟動方式

日常開發請直接在各專案目錄內啟動 Agent；僅在需要跨專案協作時，才從 `CapaRepo` 啟動：

```bash
codex --add-dir ../project-a --add-dir ../project-b
claude --add-dir ../project-a --add-dir ../project-b
```
