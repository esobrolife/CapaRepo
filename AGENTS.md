# CapaRepo — Home Repo 總入口（Public）

本儲存庫採用 **Home Repo Pattern 改進版（混合架構）**，集中版控可公開分享的共用 Agent 規則、公開 Skills 與掛載腳本。

## 核心規則（必讀）

所有 Coding Agent（Codex、Antigravity / agy、Claude Code）在執行任務前，請先遵守以下規範：
- 通用核心規則：`docs/rules/base.md`
- 編碼與開發慣例：`docs/coding-standards.md`
- 術語表：`docs/glossary.md`

建立、收錄、更新技能或寫入知識庫前，先重讀現行 [通用規則](docs/rules/base.md) 對應章節並確認實際落點。可從總庫執行 `python3 -B scripts/read_rules.py <目標專案> --topic skills` 核對來源，寫入知識時改用 `--topic knowledge`。製作工具的預設輸出目錄不取代規則。

## 本機私有擴充（可選）

若本機存在未版控的 `.local.env`：
- `PRIVATE_REPO_DIR` 指向個人 Private Repo（含個人知識庫、私人專案導航清單 `private-config/projects.md`、公司補充規則 `private-config/rules/company.md` 與私人 Skills）。
- `KNOWLEDGE_DIR` 指向個人知識庫根目錄；需要查詢或產出知識時，請先讀取 `${KNOWLEDGE_DIR}/_index.md`，不要一次掃描全庫。
- 若本機未設定 `.local.env`，所有公開規則與公開 Skills 仍須能獨立降級運作。

## 技能總庫與 Bundles 分組架構

新建自製 Skill 先依 [技能分流與同步](docs/rules/skills.md) 查重。已配置 KnowRepo 時預設私人，跨專案使用和加入 `default` 都不代表同意公開。

- **平放總庫（不依 Bundle 分資料夾）**：
  - `skills/<skill>/`：公開技能總庫（自製技能加 `eso-` 前綴；外部收錄技能保留原名並附帶 `SOURCE.md`）。
  - `${PRIVATE_REPO_DIR}/private-skills/<skill>/`：私人技能總庫（可選）。
  - `.local-skills/<skill>/`：從 GitHub 外部匯入的本機快取區（不進 Git，來源清單由 `external-skills.json` 記錄，可隨時升格收錄至 Repo）。
- **單一分組來源（`bundles.json`）**：
  - `CapaRepo/bundles.json` 定義公版預設 Bundles（`default`、`company`、`marketing`、`blender`、`photo`）。
  - 個人於面板拖拉調整的分組存於 `${PRIVATE_REPO_DIR}/private-config/bundles.json`（純 `CapaRepo` 環境自動降級存於 `.local-bundles.json`）。

維護 Product Studio 流程或相關手冊時，先讀 [AI 維護指南](docs/product-studio/maintenance.md) 核對主檔、分組、順序與回歸方式。

## 啟動原則

1. **日常開發**：請直接在各專案目錄內啟動 Agent，保持獨立記憶、Session 與 Sandbox 隔離。
2. **跨專案任務**：僅在需要同時操作多個專案時，從 `CapaRepo` 啟動並透過 `--add-dir` 明確授權目標目錄。
