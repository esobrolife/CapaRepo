---
title: CapaRepo + KnowRepo 雙倉系統架構與建置指南
category: 30-resources
tags: [ai-agent, workflow, knowledge-base, bundles, guide]
updated: 2026-12-09
summary: 完整紀錄 Public Home Repo（CapaRepo）與 Private 互動知識庫（KnowRepo）的雙倉設計、Bundles 多選掛載與新使用者建置指引
interactive: false
visibility: public
---

# CapaRepo + KnowRepo 雙倉系統架構與建置指南

本文件記錄整套跨工具（Codex、Antigravity / agy、Claude Code）與跨平台（macOS / Windows / Linux）個人 Agent 資產與知識庫架構，同時作為新使用者複製建立自己 Private `KnowRepo` 的完整藍圖。

## 1. 為什麼採「雙 Repo 鬆耦合」架構？

| 面向 | `CapaRepo`（Public Git Repo） | `KnowRepo`（Private Git Repo） |
| :--- | :--- | :--- |
| **定位** | 共用規則、公開 Skill Bundles、掛載工具、公開知識同步區 | 個人私有知識庫、私人專案清單、私人 Skills、公司補充規則 |
| **分享性** | 100% 可公開分享，不含任何本機路徑或私人資料 | 永遠私有版控，不對外公開 |
| **耦合方式** | 透過不進 Git 的 `.local.env` 讀取 `CAPA_REPO_DIR` / `PRIVATE_REPO_DIR` / `KNOWLEDGE_DIR`；無 `.local.env` 時可獨立降級運作 | 透過網頁開關或 `export-public.py` 僅將標記 `visibility: public` 的知識同步至 `CapaRepo/knowledge/` |

## 2. Skill 分層：Bundles 多選 ＋ 命名規範

- **領域 Bundles（避免無關技能浪費 Token 或誤觸發）**：
  - `default/`：全專案預設通用（必含）。
  - `company/`：公司專案補充規則（`company.md`）與限定技能。
  - `marketing/`、`blender/`、`photo/` 等：依專案需求在管理面板多選勾選。
  - Private 端採**自動對稱支援**：`KnowRepo/private-skills/<bundle>/` 若存在即一併掛載，無需預建空目錄。
- **自製 vs 外部識別（不增加資料夾深度）**：
  - 自製 Skill 統一加上 `eso-` 前綴（例如 `eso-knowledge-author`、`eso-writing`）。
  - 外部引入 Skill 保留原名，附帶 `SOURCE.md` 與原 `LICENSE`，並排除 `node_modules/` 與 `.git/`。

## 3. 專案層級掛載（方案 B）與零指令操作

- 啟動方式：雙擊 `CapaRepo/開啟專案掛載管理.command`（macOS）或 `.bat`（Windows），自動於 `http://127.0.0.1:8766/` 開啟面板（重開時自動優雅停掉舊服務）。
- 掛載動作（`scripts/setup_links.py`）：
  1. 在目標專案建立 `.capa/rules/` 與 `.capa/.local.env` 軟連結。
  2. 將勾選的 Bundles 內所有 Skills 同步軟連結至 `.agents/skills/`、`.claude/skills/`、`.gemini/skills/`。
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
│   ├── projects.md                 # 本機專案導航清單
│   └── rules/company.md            # 公司補充規則（選用）
└── private-skills/
    ├── default/                    # 私人通用技能
    └── company/                    # 公司內部機密技能（選用）
```

最後複製 `CapaRepo/.local.env.example` 為 `CapaRepo/.local.env` 並填入本機的 `CAPA_REPO_DIR`、`PRIVATE_REPO_DIR` 與 `KNOWLEDGE_DIR` 即可完成串接。
