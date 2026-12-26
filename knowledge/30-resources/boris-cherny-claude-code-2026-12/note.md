---
title: Boris Cherny：12 項 Claude Code 工作方式（2026-12）
category: 30-resources
tags: [ai-agent, claude-code, workflow, verification, automation]
updated: 2026-12-25
summary: 整理 Claude Code 創造者 Boris Cherny 於 2026-12-23 發表的 25 則串文，含 12 項做法、圖片與影片內容、verify skill 寫法，以及官方文章對費用與審查規則的補充
interactive: false
visibility: public
---

# Boris Cherny：12 項 Claude Code 工作方式（2026-12）

> 他把執行搬到雲端、把調度交給 Projects，自己只講目標和做決定。前提是 Claude 能自己驗證成果。

圖解版見同目錄 `index.html`。內文為中文轉述，提示詞只寫大意，逐字原文請開各項連結。

## 01. 和以前相比，改了什麼

| 面向 | 以前 | 現在 | 項目 |
| :--- | :--- | :--- | :---: |
| 調度 | 開多個終端機分頁，各有一份 checkout，人來回切換 | 在 Projects 交代，由 Claude 調度 subagent | 1 |
| 執行位置 | 本機 | 雲端，只有本機才能做的事留在本機 | 2 |
| 權限 | 逐次按同意 | auto mode | 3 |
| 提示詞 | 逐步指示並盯進度 | 像對同事一樣講目標 | 6 |
| 任務大小 | 修一個測試、一個 bug | 整組問題，並持續維持 | 12 |
| 驗證 | 讓 Claude 能檢查自己的成果 | 不變，他認為這項和一年前一樣重要 | 4 |

## 02. 執行環境

### 1/ 95% 在 Projects，5% 在 Tag（[原文](https://www.threads.com/@boris_cherny/post/DhTZLKfEwGE)、[續](https://www.threads.com/@boris_cherny/post/DhTZL0yk0aE)）

- 多分頁、多 checkout 的做法會切碎注意力，時間都花在切換上。
- 現在同時進行幾個 Project。Claude 調度 subagent 做事，需要協助時才回來找他，一次能推進的工作比單一 session 多。
- 不用 Projects 時，就在 Slack 裡用 Tag。他已很少用 CLI，但說很多同事仍偏好 CLI，沒有一體適用的做法。
- 入口：Claude 桌面版的 Code 分頁，建立 project。

### 2/ 全部在雲端執行（[原文](https://www.threads.com/@boris_cherny/post/DhTZMPXE8ly)、[續](https://www.threads.com/@boris_cherny/post/DhTZNAqk-Ap)）

- 本機的痛點：筆電不能闔上、要維護多份 checkout 並清理舊 worktree、同時跑太多 `tsc` 會讓筆電當掉。
- 約六個月前全部改到雲端。做完初始設定後，Claude 可無人看管跑數小時、數天到數週。
- 仍留在本機的例子：查 Wi-Fi 變慢的原因、清理硬碟。

### 3/ 一律使用 auto mode（[原文](https://www.threads.com/@boris_cherny/post/DhTZNbNkxcd)、[續](https://www.threads.com/@boris_cherny/post/DhTZN1-k6xG)）

- 由第二個 Claude 判斷每個工具呼叫能否放行，減少人工按同意。
- 他說會越用越準。誤擋時執行 `/permissions`，可只放行這次，或以後都放行。
- 他說 auto mode 免費且所有方案預設包含。適用範圍見第 07 節的補充。

## 03. 交代任務與提供資訊

### 6/ 講想要的結果，不規定步驟（[原文](https://www.threads.com/@boris_cherny/post/DhTZPyME0ae)、[範例](https://www.threads.com/@boris_cherny/post/DhTZQJmE3I-)）

以處理 flaky test 為例（大意）：

- **不好**：指定掃描哪個資料夾、每個測試跑 5 次、結果寫進哪個檔案、再開新 agent 逐一複查，最後列清單等人決定修哪些。
- **好**：修掉所有 flaky test 的根因，用 CI 資料找出它們，要徹底，每週做一次。

好的版本仍交代了四件事：目標、資料來源、完成標準、頻率。（這個歸納是本筆記整理）

### 7/ 給 Claude 你在用的工具（[原文](https://www.threads.com/@boris_cherny/post/DhTZQovE47P)、[續](https://www.threads.com/@boris_cherny/post/DhTZRBmE8UI)）

- Claude 判斷錯誤或看不到全局時，他會問：當時缺了什麼資訊？
- 每個 session 都接上的 MCP：GitHub、Datadog、Slack、BigQuery、Google Docs 等，讓 Claude 看到和他一樣的脈絡。

### 8/ 把產品原則、設計原則、威脅模型寫進 repo（[原文](https://www.threads.com/@boris_cherny/post/DhTZRj9E7UM)、[續](https://www.threads.com/@boris_cherny/post/DhTZSFOE2B8)）

- 他開始嘗試放 `docs/PRODUCT.md`、`docs/DESIGN.md`、`docs/SECURITY.md`，讓團隊和 Claude 共用同一套原則。
- 威脅模型特別有用。沒寫時，Claude 可能假設最壞情況而過度保守。

## 04. 驗證與品質

### 4/ 讓 Claude 能檢查自己的成果（[原文](https://www.threads.com/@boris_cherny/post/DhTZOTSkwvs)、[續](https://www.threads.com/@boris_cherny/post/DhTZO-8E4w5)）

- 要能端到端測試：桌面版內建的 iOS 模擬器、可操作網站的 Chrome 擴充功能，或能啟動服務的 Docker container。
- 做法是建立名為 `verify` 的 skill，放在相關的 `.claude/skills/`。一個 codebase 可以有多個，也可以巢狀放置，Claude 會挑適合的用。
- 寫法見第 06 節。

### 9/ 自動化審查、stewarding 與核准（[原文](https://www.threads.com/@boris_cherny/post/DhTZSk9E5_7)、[續](https://www.threads.com/@boris_cherny/post/DhTZTCrE1D5)）

- 在 Anthropic，多數 code review、stewarding（修測試與建置、處理審查留言，直到 PR 能合併）和 PR 核准由 Claude 完成。
- 他說這減輕了人的負擔，也提升可靠度和品質，因為 Claude 看得比人仔細。
- 在 session 內可用 `/code-review medium`，最後一個字是 effort，要便宜快速就用 `low`。他自己都在 CI 跑。

### 10/ 用 Claude 做最佳化（[原文](https://www.threads.com/@boris_cherny/post/DhTZTfPE4Wz)、[範例](https://www.threads.com/@boris_cherny/post/DhTZT56k9Pt)）

- 他認為從 Opus 4.8 起 Claude 很擅長最佳化，用在 CI 時間、bundle 大小和產品效能。
- 要搭配第 4 項，Claude 才能自己量測與驗證。
- 範例都有明確數字（大意）：CI 時間的 p90 低於 5 分鐘並每週調整；點按鈕後頁面在 500 ms 內載入，反覆測到達標為止。

## 05. 持續運作與放大範圍

### 5/ 大量使用 routines（[原文](https://www.threads.com/@boris_cherny/post/DhTZPYzk3et)）

- 每週排程的維護工作：刪死碼、fuzzing 找當機、把已上線的實驗併回主程式、加速 CI、縮小 bundle、更新文件。
- 直接請 Claude 或 Tag 建立即可，提示詞不必雕琢。

### 11/ 請 Claude 用影片與 artifact 解釋程式碼（[原文](https://www.threads.com/@boris_cherny/post/DhTZUSKk3Wu)、[範例影片](https://www.threads.com/@boris_cherny/post/DhTZD81ky53)）

- 用在陌生的 codebase，或 Claude 建好的複雜系統。看完可以追問取捨、關鍵決策和核心系統。
- 他也把這些內容附進 code review，或拿來和同事討論設計。

### 12/ 交代你覺得太難的事（[原文](https://www.threads.com/@boris_cherny/post/DhTZVi1E0hN)、[續](https://www.threads.com/@boris_cherny/post/DhTZV_4k_xt)）

- 他認為這是最多人做錯的一項：模型一直變強，用法卻停在剛開始的時候。
- 放大方式：修一個測試 → 修好全部並維持；修一個 bug → 監看回饋佇列，逐一修正並驗證；做一小塊 → 設計並建置整個系統，關鍵架構決策再找人。
- 現在做不到，就過一兩個月再試。

### 留言補充：effort 用 medium（[原文](https://www.threads.com/@boris_cherny/post/DhTqlLDk_j4)）

讀者問截圖裡為何是 Opus 5.6 medium。他說幾乎所有事都用 medium，因為在這個模型上能力和 high 差不多、成本較低。每個模型不同，應查 system card，或直接用預設值。

## 06. 圖片與影片內容

| 項目 | 內容 | 值得注意的地方 |
| :---: | :--- | :--- |
| [1](https://www.threads.com/@boris_cherny/post/DhTZLKfEwGE/media) | 名為 CC Sandboxing 的 Project。左側是 Claude 的夜間進度報告，右側是任務面板 | 報告把待核准的 PR 依主題和需要誰核准分成 7 列，並說明他一個人核准就能先合併哪幾列。右側任務標示正在等他，列出已完成步驟、卡住的原因和產出的 PR |
| [2](https://www.threads.com/@boris_cherny/post/DhTZMPXE8ly/media) | 執行位置選單 | 三個選項：Cloud（已勾選）、Local（需開桌面版）、Other machines |
| [4](https://www.threads.com/@boris_cherny/post/DhTZOTSkwvs/media) | 終端機顯示 Claude Code CLI 的 `.claude/skills/verify/SKILL.md` | 全文很短，只有觸發條件和三個步驟 |
| [11](https://www.threads.com/@boris_cherny/post/DhTZD81ky53) | 約 17 秒的影片，解說他的開源專案 json-schema-to-typescript | 用同一份 User schema 走完 9 個階段，每階段只顯示名稱、檔案路徑和一句說明 |

影片的 9 個階段：prenormalizer → dereferencer → linker → validator → normalizer → parser → optimizer → generator → formatter。底色隨資料型態改變：JSON Schema、語法樹、TypeScript。

### verify skill 的寫法

圖中的 skill 有這些要素：

1. **description 寫明何時用、何時不用**：改變 CLI 行為的修改在交付前要用，只改文件或測試時不用。
2. **先建置**：直接給命令和執行目錄。
3. **設法弄壞它**：用 workflow 找邊界情況，例如異常或超大輸入、中途按 Escape、同一件事做兩次、不同啟動參數、關閉 flag。
4. **回報證據**：說明跑了什麼、看到什麼，無法建置或啟動就附錯誤。

以下是依這個結構改寫的通用範本，不是原文：

```markdown
---
name: verify
description: 實際執行這次改動並設法弄壞它。會改變產品行為的修改，交付前必用；只改文件或測試時不用。
---

在 <子專案目錄> 執行。

1. 建置：<建置命令>
2. 從使用者入口操作這次改動，至少試過：異常與超長輸入、中途取消、重複執行、重新開啟後的狀態、關閉功能開關
3. 列出實際執行的操作和看到的結果。無法建置或啟動時，附上錯誤訊息
```

## 07. 官方文章的補充

以下來自他在串文中連結的兩篇官方文章，不是串文內容。

### Auto mode（[文章](https://claude.com/resources/articles/auto-mode-default-in-claude-code)，2026-08-07，10-22 有更新說明）

- **費用**：Pro、Max、Ultra、Team 不再計算分類器的額外用量。Enterprise 與 API 在文中仍需自行開啟，文意顯示當時仍會計費。這比串文說的「所有方案」窄，使用前先查現行文件。
- **對照測試**：1,053 名付費測試者中，人工審核擋下危險命令的比例是 13.6%，auto mode 是 89%。
- **限制**：連續擋下 3 次，或單一 session 累計 20 次，就退回人工核准。官方也說它不能消除風險，高風險的正式環境變更仍建議人工檢查。

### Code review（[文章](https://claude.dev/blog/solving-code-review-at-anthropic/)，2026-10-15）

| 風險 | 例子 | 需要的人工核准 |
| :--- | :--- | :---: |
| 低 | 文件、文案、內部功能、flag 後的新增 | 0，但自動審查與安全檢查須通過 |
| 中 | 一般產品變更 | 1 人 |
| 高 | 最高風險的程式碼與指定路徑 | 2 人 |

- 風險由分類器判定，不由作者決定。指定的敏感路徑和 CI workflow 檔一定要人看。
- Agent 的核准不算人工核准。
- 較寬鬆的流程只適用於信任名單上的作者，文中沒有講清楚低風險變更是否也受此限制。
- 6 月到 9 月，Claude Code 的合併 PR 數增加超過一倍，需要還原的比例下降超過 40%（官方自述）。

## 08. 套用順序（本筆記的建議，不是 Boris 的說法）

1. 先在一個 repo 建立 `verify` skill，確認 Claude 能從使用者入口跑完一次。
2. 再開 auto mode 或改到雲端，讓它跑得更久。
3. 挑一項維護工作排成每週一次，看過幾次結果再增加。
4. 最後才放大任務範圍。

沒有驗證就拉長無人看管的時間，只會累積更多沒檢查過的產出。這和 [Lauren Tan 的導入順序](../lauren-tan-agent-determinism/note.md)一致：先強化驗證，再自動化外層流程。

延伸閱讀：這份指南沒談到獨立驗證、權限邊界、停止條件等問題，答案見[放手給 Agent 之前](../agent-autonomy-six-questions/note.md)。

## 09. 來源與限制

- 原始串文：[Threads](https://www.threads.com/@boris_cherny/post/DhTZKwek_om)，2026-12-23 19:36 UTC（台灣時間 12-24 03:36），共 25 則，全部讀過。
- 同步發表於 [X](https://x.com/bcherny/status/2135821781680509089)。X 無法自動讀取，沒有逐字比對兩邊內容。
- 圖片看過原圖，影片以 9 個時間點的畫面整理，未確認有無旁白。產生影片的 [session](https://claude.ai/code/cshk_01VZTty5FLrbx8apND1fHQ1ZV71VoPrsZAZu2qhLPSMsGz) 需登入，沒有讀取。
- 第 07 節的兩篇官方文章是透過網頁摘要工具讀取，引用數字前請回原文確認。
- 他任職於 Anthropic，用量條件和一般使用者不同。多則留言質疑這套做法需要近乎無限的 token，也有人說 Projects 和雲端 session 比本機分頁更耗用量；另有讀者表示每月 100 美元的方案已經夠用。串文沒有提供成本數字。
- 部分媒體把「修 flaky test」列進第 5 項的每週維護清單。Threads 原文的清單沒有這項，它出現在第 6 項的提示詞範例。
