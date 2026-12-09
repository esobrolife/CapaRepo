# CapaRepo — Home Repo 總入口（Public）

本儲存庫採用 **Home Repo Pattern 改進版（混合架構）**，集中版控可公開分享的共用 Agent 規則、公開 Skills 與掛載腳本。

## 核心規則（必讀）

所有 Coding Agent（Codex、Antigravity / agy、Claude Code）在執行任務前，請先遵守以下規範：
- 通用核心規則：`docs/rules/base.md`
- 編碼與開發慣例：`docs/coding-standards.md`
- 術語表：`docs/glossary.md`

## 本機私有擴充（可選）

若本機存在未版控的 `.local.env`：
- `PRIVATE_REPO_DIR` 指向個人 Private Repo（含個人知識庫、私人專案導航清單 `private-config/projects.md`、公司補充規則 `private-config/rules/company.md` 與私人 Skills）。
- `KNOWLEDGE_DIR` 指向個人知識庫根目錄；需要查詢或產出知識時，請先讀取 `${KNOWLEDGE_DIR}/_index.md`，不要一次掃描全庫。
- 若本機未設定 `.local.env`，所有公開規則與公開 Skills 仍須能獨立降級運作。

## 技能分層（Bundles 架構）

- `skills/default/`：公開通用技能（所有專案預設掛載）。
- `skills/<bundle>/`：依領域／情境按需多選掛載的公開技能包（例如 `company/`、`marketing/`、`blender/`、`photo/`）。
- 私人技能位於 `${PRIVATE_REPO_DIR}/private-skills/<bundle>/`（自動對稱掛載，不需預建空資料夾）。
- 自製技能統一加上 `eso-` 前綴；外部引入技能保留原名並附帶 `SOURCE.md`。

## 啟動原則

1. **日常開發**：請直接在各專案目錄內啟動 Agent，保持獨立記憶、Session 與 Sandbox 隔離。
2. **跨專案任務**：僅在需要同時操作多個專案時，從 `CapaRepo` 啟動並透過 `--add-dir` 明確授權目標目錄。
