# CapaRepo

基於 **Home Repo Pattern 改進版（混合架構）** 的個人公開共用設定與 Skills 儲存庫，支援 **Codex**、**Antigravity (agy)** 與 **Claude Code**。

## 目錄結構

```text
CapaRepo/
├── AGENTS.md                   # 共用入口規則主檔（SSOT）
├── CLAUDE.md                   # 以 @AGENTS.md 引入，避免重複維護
├── .local.env.example          # 本機私有設定範本（複製為 .local.env，不進 Git）
├── docs/
│   ├── rules/base.md           # 通用核心規則（含知識庫與 Skill/Rule 維護規範）
│   ├── coding-standards.md     # 通用編碼慣例
│   └── glossary.md             # 術語表
├── skills/
│   ├── default/                # 公開通用技能（所有專案預設掛載）
│   │   └── knowledge-author/   # 自動產出「人機雙棲」知識頁與更新索引
│   └── company/                # 公開但僅公司流程啟用的技能（如 bmad）
└── scripts/
    └── setup-links.sh          # 專案層級掛載腳本（方案 B）
```

## 快速上手：掛載到目標專案

本儲存庫採用**方案 B（專案層級軟連結）**，不會寫入全域規則，也不會修改目標專案的 `.gitignore`（改寫入 `.git/info/exclude`）。

```bash
# 1. 一般專案（個人／外包）：預設只掛通用規則與 default 技能（不含公司 bmad）
./scripts/setup-links.sh link /path/to/your-project

# 2. 公司專案：加上 company 參數，額外掛載公司規則與 company 技能（如 bmad）
./scripts/setup-links.sh link /path/to/company-project company

# 3. 檢視掛載狀態
./scripts/setup-links.sh status /path/to/your-project

# 4. 一鍵乾淨移除掛載
./scripts/setup-links.sh unlink /path/to/your-project
```

> 掛載完成後，若目標專案尚未引入規則，請在該專案的 `AGENTS.md`（或 `CLAUDE.md`）開頭加上提示讀取 `.capa/rules/base.md`（公司專案可再加一行 `.capa/rules/company.md`）。腳本絕不會覆蓋專案既有的 `AGENTS.md`。

## 跨專案任務啟動方式

日常開發請直接在各專案目錄內啟動 Agent；僅在需要跨專案協作時，才從 `CapaRepo` 啟動：

```bash
# Codex
codex --add-dir ../project-a --add-dir ../project-b

# Claude Code
claude --add-dir ../project-a --add-dir ../project-b
```

## 串接個人 Private Repo（選用）

複製 `.local.env.example` 為 `.local.env`（已列入 `.gitignore`）並填入你的 Private Repo 路徑，即可在不公開私人資產的前提下，讓 `setup-links.sh` 與 `knowledge-author` 自動串接你的個人知識庫、私人技能與公司補充規則。
