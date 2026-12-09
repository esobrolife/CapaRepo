---
title: Home Repo Pattern 實務解析與改進指南
category: 30-resources
tags: [ai-agent, workflow, git, codex, claude-code]
updated: 2026-12-09
summary: 多專案環境下以混合架構管理共用 AGENTS.md 與 Skills，兼顧獨立記憶、沙盒隔離與跨專案協作
interactive: false
visibility: public
---

# Home Repo Pattern 實務解析與改進指南

> 多專案環境下的架構取捨，以及 Codex、Antigravity 與 Claude Code 的最佳落地配置

## 01. 什麼是 Home Repo Pattern？

**Home Repo Pattern** 是將跨專案共用的 Skills、Agent 設定檔（如 `AGENTS.md`）與開發規範集中到單一 Git 儲存庫，並在其中放置指向各獨立專案的「純文字導航指標」，讓開發者統一從 Home Repo 啟動 Coding Agent。

## 02. 核心用途與適用場景

- **多 Repo 跨專案協作**：適用於前後端分離、微服務等「改一個功能需同時動多個 Repo」的開發情境。
- **共用資產版本控制**：取代本機端（如 `~/.codex/`、`~/.claude/`）無法 Git 版控與團隊同步的資料夾。
- **無法轉用 Monorepo 的替代方案**：當公私有 Repo 混用或團隊不願合併程式碼時，提供輕量級的統一入口。
- **CI 與自動化環境**：在沙盒中只需先拉取 Home Repo，即可由 Agent 按指標自動 Clone 其他專案執行任務。

## 03. 主要優點

- **單一真相來源（SSOT）**：共用 Skills 與編碼規範集中管理，修改一次即全專案生效，消除四散重複。
- **不破壞既有架構**：不需動到各專案的 Git 歷史、遠端倉庫或 Issue Tracker，比 Git Submodules 更輕量。
- **全局視野與批次修改**：Agent 能一次讀取多個專案的架構與文件，適合進行跨專案重構與規劃。
- **支援漸進式擴展**：Repo 數少於 20 個時直接平鋪列出；達數百個時可依領域拆分清單檔，避免上下文過載。

## 04. 轉折：實務上的缺點與踩雷點

> **核心矛盾**：此 Pattern 假設「所有工作都從 Home Repo 啟動」，但主流 Coding Agent 的記憶與安全機制皆綁定於「啟動目錄（CWD）」，硬套會與工具底層設計直接衝突。

- **Session 歷史與自動記憶混亂**：所有專案從同一個目錄啟動時，A、B、C 的對話紀錄與 Auto-Memory 會混在同一個記憶池中，重開 Session 時極易發生上下文串台。
- **沙盒寫入權限受阻**：部分工具（如 Codex）預設鎖定只能寫入啟動當下的 Git Repo，從 `home/` 去改 `../project-a` 會被沙盒攔截，需反覆放寬權限。
- **獨立專案的額外負擔**：若 A、B、C 是各自獨立的專案，90% 時間只需在單一專案內作業，統一從 `home/` 啟動反而增加路徑跳轉與誤改風險。

## 05. 改進方案：「只取一半」的混合架構

保留 Home Repo 作為**純共用設定與 Skills 倉庫**的優點，但放棄「所有任務都從 Home 啟動」的做法，改為**日常獨立啟動、跨專案才進 Home**。

- **日常開發（90% 時間）**：直接在 `project-a/` 內啟動 Agent，確保 Session 歷史、自動記憶與沙盒邊界 100% 乾淨隔離。
- **共用規則同步**：透過軟連結（Symlink）將 `home/` 的 Skills 與規範自動注入各專案（若本機有不同性質專案，採專案層級 Symlink 並寫入 `.git/info/exclude`）。
- **偶發跨專案任務（10% 時間）**：僅在需要同時修改多個專案時，才從 `home/` 啟動並明確授權目標目錄。

## 06. 多工具實務配置設計

| 設計面向 | OpenAI Codex | Anthropic Claude Code |
| :--- | :--- | :--- |
| **設定檔名稱** | `AGENTS.md` | `CLAUDE.md`（可用 `@AGENTS.md` 引入） |
| **共用規則同步** | 全域連結 `~/.codex/AGENTS.md` 或專案層級軟連結 | 全域連結 `~/.claude/CLAUDE.md` 或專案層級軟連結 |
| **共用 Skills 同步** | `~/.codex/skills/` 或專案內 `.agents/skills/` | `~/.claude/skills/` 或專案內 `.claude/skills/` |
| **日常啟動位置** | 各專案資料夾內執行 `codex` | 各專案資料夾內執行 `claude` |
| **跨專案啟動方式** | 在 `home/` 執行：`codex --add-dir ../project-a --add-dir ../project-b` | 在 `home/` 執行：`claude --add-dir ../project-a --add-dir ../project-b` |

### 實務落地建議

1. **同時使用多家工具時**：在 `home/` 中以 `AGENTS.md` 為主檔，另建一份 `CLAUDE.md` 寫入一行 `@AGENTS.md`，避免維護重複規則。
2. **本機有多種無關專案時**：請勿寫入全域設定檔；改將共用規則軟連結進各目標專案資料夾（並寫入 `.git/info/exclude`），再於專案設定檔開頭要求 Agent 先行讀取。
