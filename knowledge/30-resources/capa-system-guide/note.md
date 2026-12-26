---
title: CapaRepo + KnowRepo 雙倉系統架構與建置指南
category: 30-resources
tags: [ai-agent, workflow, knowledge-base, bundles, guide]
updated: 2026-12-27
summary: 完整紀錄 Public Home Repo（CapaRepo）與 Private 互動知識庫（KnowRepo）的雙倉設計、Bundles 多選掛載與新使用者建置指引
interactive: false
visibility: public
---

# CapaRepo + KnowRepo 雙倉系統架構與建置指南

本文件記錄整套跨工具（Codex、Antigravity / agy、Claude Code）與跨平台（macOS / Windows / Linux）個人 Agent 資產與知識庫架構，同時作為新使用者複製建立自己 Private `KnowRepo` 的完整藍圖。

## 1. 為什麼採「雙 Repo 鬆耦合」架構？

| 面向 | `CapaRepo`（Public Git Repo） | `KnowRepo`（Private Git Repo） |
| :--- | :--- | :--- |
| **定位** | 共用規則、公開 Skills 與分組、掛載工具、公開知識同步區 | 個人私有知識庫、私人專案清單、私人 Skills、公司補充規則 |
| **分享性** | 100% 可公開分享，不含任何本機路徑或私人資料 | 永遠私有版控，不對外公開 |
| **耦合方式** | 透過不進 Git 的 `.local.env` 讀取 `CAPA_REPO_DIR` / `PRIVATE_REPO_DIR` / `KNOWLEDGE_DIR`；無 `.local.env` 時可獨立降級運作 | 透過網頁開關或 `export-public.py` 僅將標記 `visibility: public` 的知識同步至 `CapaRepo/knowledge/` |

## 2. Skill 怎麼放、怎麼分組

**放在哪裡和給誰用，是兩件事。** 資料夾只決定公開或私人，哪些專案會載入由 `bundles.json` 決定。

- **平放，不依分組建資料夾**：
  - `CapaRepo/skills/<skill>/`：公開的 Skill。
  - `KnowRepo/private-skills/<skill>/`：私人的 Skill。
  - **套件資料夾**：必須一起使用、會互相引用的一組 Skill，可以多包一層 `<套件>/<skill>/`，附一份 `README.md` 說明整套。掛載時仍是每支各自連結。
- **分組（Bundles）只寫在 `bundles.json`**：
  - `default`：全專案預設載入。
  - `company`：公司專案的補充規則（`company.md`）與限定 Skill。
  - `marketing`、`blender`、`photo` 等：依專案需求在管理面板勾選，避免無關的 Skill 浪費 Token 或誤觸發。
  - 個人調整的分組放在 `KnowRepo/private-config/bundles.json`，會整份取代公開版的預設。
- **命名**：
  - 自製 Skill 依指定的名稱，沒有指定就加 `eso-` 前綴，例如 `eso-knowledge-author`。一整套的 Skill 可以共用自己的前綴，方便搜尋，也避免和外部撞名。
  - 外部引入的 Skill 保留原名，附帶 `SOURCE.md` 與原 `LICENSE`，並排除 `node_modules/` 與 `.git/`。
- **一支對一個效果**：名稱就是做完會得到的結果，叫了就做完，不必再接參數。同一支出現第二種用途時，就拆成兩支。

## 3. 專案層級掛載（方案 B）與零指令操作

- 啟動方式：雙擊 `CapaRepo/開啟專案掛載管理.command`（macOS）或 `.bat`（Windows），自動於 `http://127.0.0.1:8766/` 開啟面板（重開時自動優雅停掉舊服務）。
- 掛載動作（`scripts/setup_links.py`）：
  1. 在目標專案建立 `.capa/rules/` 與 `.capa/.local.env` 軟連結。
  2. 將勾選的 Bundles 內所有 Skills 同步軟連結至 `.agents/skills/`、`.claude/skills/`、`.gemini/skills/`。Antigravity 不讀指向專案外的連結，另外在 `.agent/skills/` 放一份同步的副本，改了 Skill 要重新同步。
  3. 將所有掛載路徑寫入目標專案的 `.git/info/exclude`（不動 `.gitignore`，絕不覆蓋既有 `AGENTS.md` / `CLAUDE.md`）。

## 4. 人機雙棲互動式知識庫（`KnowRepo`）

每篇知識獨立成 `<category>/<slug>/`（依 PARA 分類 `00-inbox`、`10-areas`、`20-projects`、`30-resources`、`40-archive`、`templates`）：
- **`note.md`**：給 AI 快速檢索的純文字主檔，含統一 YAML Frontmatter（`title`, `category`, `tags`, `updated`, `summary`, `interactive`, `visibility`；預設 `visibility: private`）。
- **`index.html`**：給人類舒適閱讀的互動網頁，套用 `shared/reader.css`、`shared/reader.js`，支援嵌入 `assets/` 圖檔、本地離線 Chart.js（`shared/vendor/chart.umd.min.js`）與原生 HTML 互動滑桿。
- **零指令操作與公開同步**：雙擊 `KnowRepo/開啟知識庫.command`（或 `.bat`）開啟 `http://127.0.0.1:8765/`：
  - 點卡片右上角 **「🌐 公開 / 🔒 私人」** 即時改寫 `note.md`、執行 `build-index.py`（更新 `manifest.js` 與 `_index.md`）並同步公開篇目至 `CapaRepo/knowledge/`。
  - 點頂部 **「☁️ 推送至 GitHub」** 將 `KnowRepo` 與 `CapaRepo/knowledge/` 一鍵 Commit & Push（僅 stage `CapaRepo/knowledge/`，不誤推其他修改）。

## 5. 給新使用者：建立自己 Private `KnowRepo` 的建置規格

若其他人 Clone 了 `CapaRepo` 並希望建立一套相同的 Private `KnowRepo`，可請任意 Coding Agent 依以下結構初始化：

```text
KnowRepo/（獨立 Private Git Repo，與 CapaRepo 同層）
├── .gitignore
├── README.md
├── 開啟知識庫.command / .bat        # 呼叫 scripts/serve.py
├── index.html                      # 知識庫總覽入口（搜尋、分類/標籤篩選、公開/私人開關、推送按鈕）
├── manifest.js / _index.md         # 由 scripts/build-index.py 自動產生
├── shared/
│   ├── reader.css / reader.js      # 統一閱讀樣式、深淺色切換、自動目錄 TOC
│   └── vendor/chart.umd.min.js     # 本地版 Chart.js（100% 離線可用）
├── scripts/
│   ├── build-index.py              # 掃描所有 note.md Frontmatter 產生 manifest.js 與 _index.md
│   ├── export-public.py            # 將 visibility: public 同步至 ../CapaRepo/knowledge/
│   └── serve.py                    # 零依賴本機服務（port 8765，提供 toggle/sync/publish/shutdown API）
├── 00-inbox/ 10-areas/ 20-projects/ 30-resources/ 40-archive/ templates/
├── private-config/
│   ├── managed-projects.json       # 專案掛載清單（由 project-hub 自動讀寫）
│   ├── bundles.json                # 個人的 Skill 分組
│   ├── projects.md                 # 本機專案導航清單
│   └── rules/company.md            # 公司補充規則（選用）
└── private-skills/                 # 平放，分組寫在 bundles.json
    ├── <skill>/SKILL.md            # 單獨使用的 Skill
    └── <套件>/<skill>/SKILL.md     # 必須一起使用的一組
```

最後複製 `CapaRepo/.local.env.example` 為 `CapaRepo/.local.env` 並填入本機的 `CAPA_REPO_DIR`、`PRIVATE_REPO_DIR` 與 `KNOWLEDGE_DIR` 即可完成串接。

## 6. 多人／團隊共用版（Common Repo）演進與改造規範

若未來要將本系統作為**多人共同發 PR 維護的團隊 Common Repo**（而非單一作者主導），僅需調整以下 3 項：

| 面向 | 個人版（本系統現況） | 團隊共用版（Common Repo） |
| :--- | :--- | :--- |
| **公開知識維護權** | 統一在個人 `KnowRepo` 寫作，由 `export-public.py` 單向覆寫同步至 `CapaRepo/knowledge/` | 拿掉個人單向覆寫；團隊直接在 Common Repo 的 `knowledge/` 發 PR 維護，內建 `scripts/build-index.py` 並由 CI 檢查索引同步 |
| **自製 Skill 前綴** | 依指定名稱，沒有指定就用 `eso-` | 改為團隊或倉庫統一前綴（例如 `<team>-`），並同步更新 `docs/rules/base.md` 與 `scripts/validate_repo.py` |
| **團隊協作防線** | `docs/rules/base.md` ＋ `.github/workflows/validate.yml` | 新增 `CONTRIBUTING.md`（PR 規範、Bundle 分類、`SOURCE.md`／授權檢查），並於 CI 額外驗證 `knowledge/` 索引是否最新 |

> 即使轉為團隊 Common Repo，每位成員仍可透過本機未版控的 `.local.env` 掛載各自的私人知識庫或私人 Skills，互不干擾。

## 7. 一鍵建置 Prompt（雙情境直接複製給 Coding Agent）

### Prompt A：個人雙倉版（建立自己的 Private `KnowRepo`）

> 請閱讀 `docs/rules/base.md` 與 `knowledge/30-resources/capa-system-guide/note.md`，幫我在 `CapaRepo` 同層建立一個獨立的 Private Git Repo「KnowRepo」（含互動閱讀入口 `index.html`、`shared/` 樣式與本地 Chart.js、`scripts/build-index.py`、`export-public.py`、`serve.py`、macOS/Windows 啟動檔與 `private-config/`、`private-skills/`），設定好本機的 `CapaRepo/.local.env`，完成後自動執行索引建置驗證。

### Prompt B：團隊共用版（一開始就建立或轉換為多人 Common Repo）

> 請閱讀 `docs/rules/base.md` 與 `knowledge/30-resources/capa-system-guide/note.md` 第 6 節，先向我確認團隊倉庫名稱與自製 Skill 前綴（例如 `<team>-`），接著幫我建立（或將目前倉庫轉換為）支援多人共同維護的團隊 Common Repo：
> 1. 保留跨平台 Bundles 多選掛載面板（`scripts/project-hub.py`、`setup_links.py` 與 `.command`/`.bat`）及成員各自的 `.local.env` 私有擴充機制。
> 2. 將自製 Skill 命名規範改為指定的團隊前綴，並同步更新 `docs/rules/base.md` 與 `scripts/validate_repo.py`。
> 3. 讓 `knowledge/` 支援多人直接發 PR 維護：內建 `knowledge/scripts/build-index.py` 與 `shared/` 離線閱讀系統（含本地 Chart.js），不依賴單一人的私有倉庫覆寫。
> 4. 新增 `CONTRIBUTING.md` 並在 `.github/workflows/validate.yml` 啟用完整 CI 檢查（含 Skill 格式、`SOURCE.md`、禁推雜檔、本機路徑外洩與 `knowledge/` 索引同步檢查）。
> 5. 建置完成後，請自動執行索引建置與 `python3 scripts/validate_repo.py` 確認全數通過。
