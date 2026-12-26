---
title: Lauren Tan：把 Agent 的判斷推進確定性檢查
category: 30-resources
tags: [ai-agent, code-quality, lint, verification, architecture]
updated: 2026-12-24
summary: 整理 Lauren Tan 的 AI Engineer 演講與後續 X 貼文，說明如何用程式碼結構、靜態分析與驗證取代文字規則，並對照七類技術
interactive: false
visibility: public
---

# Lauren Tan：把 Agent 的判斷推進確定性檢查

> 每次糾正 agent，先問能不能改成程式碼裡的檢查，而不是在 AGENTS.md 多加一行。

圖解版見同目錄 `index.html`。

## 01. 核心主張：重點是信任

- 目標是大幅提高產量，同時維持甚至改善品質。做法是投資 agent 的環境，讓人能信任它會做對的事，而不是盲目信任（1:03）。
- 她認為「software factory」語意已經失焦，應改談具體技術（X 貼文）。
- 程式碼庫是 agent 最大的輸入之一。權宜寫法、過時 API 和技術債都會被當成既定模式複製（3:06、4:06）。

## 02. 倒金字塔：時間該花在哪裡（2:05）

由投入最多到最少：

1. **程式碼庫設計**：API 設計、架構、重構
2. **靜態分析與測試**：lint、型別系統、編譯器、各種測試
3. **驗證**：執行期驗證與形式化驗證
4. **文字指示**：rules、skills、AGENTS.md，只留給需要判斷的事

前兩層是確定性的，用來限制 agent 能做什麼，讓它預設就做對。

## 03. 糾正 agent 時的處理順序

1. 能否用 API 或架構設計，讓這類錯誤根本無法發生？
2. 不能的話，能否用 lint、型別或測試擋下？錯誤訊息要引導 agent 修正根因。
3. 還是不能，能否靠實際執行或形式化驗證發現？
4. 都不行才寫成文字規則，並用 evals 確認有效。

第 1、2 步直接來自演講（8:45），第 4 步的 evals 來自貼文，排成四步是本筆記的整理。

## 04. 演講中的實例

| 問題 | 做法 | 時間 |
| :--- | :--- | :--- |
| `useEffect` 需要細膩判斷，agent 常誤用 | 產品程式碼全面禁用，只允許框架內部少數位置使用 | 5:08 |
| Electron 的 main 程式碼被 import 到 renderer，造成卡頓 | 分成兩個頂層目錄，以依賴圖分析與 lint 禁止互相 import | 6:10 |
| agent 用計時器修補架構衝突，並以註解合理化 | 禁掉 99% 的註解，用 lint 錯誤訊息要求修正根因 | 7:12–8:45 |

## 05. 驗證：從審程式碼改為審產物

- 審查重點移到影片、截圖、圖表和形式化驗證（9:45）。
- **Feature map**：從使用者角度列出所有功能，讓人與 agent 有共同詞彙（10:16）。
- **自訂 CLI**：agent 重複使用同一套驅動工具，省 token 也可測試（10:16）。
- **形式化驗證**：TLA+ 檢查跨裝置通知等流程，Lean 證明虛擬列表演算法。她說仍在實驗，不是萬靈丹（10:47）。
- **UI property-based testing**：使用 Bombadil，已找到一些 UI 錯誤（11:17）。

## 06. 七類技術與演講的對照

七類清單出自 X 貼文，她說明是從演講萃取且並非完整列舉。演講本身沒有逐條講這七類。

| 類別 | 貼文列舉的技術 | 演講涵蓋 |
| :--- | :--- | :--- |
| 1. 程式碼庫結構 | 型別系統、深模組、以語法樹工具做 codemod、刪除死碼與舊 API | 多 |
| 2. 靜態分析 | 型別檢查、自訂 lint、formatter、架構與 import 邊界、死碼偵測 | 多 |
| 3. 測試 | 整合與 E2E（少寫單元測試）、snapshot、property-based、fuzzing、model-based、differential、contract、mutation | 部分 |
| 4. 形式化方法 | TLA+、Lean、Coq、Z3、design by contract | 部分 |
| 5. 執行期 | assertions、invariants、確定性模擬測試、錄製重播、可觀測性、feature flags、canary | 部分 |
| 6. 回饋迴圈 | CI gates、hermetic builds、沙盒、快速測試、evals | 少 |
| 7. Agent 判斷 | rules、skills、prompts、code review，只處理以上工具無法判定的事 | 部分 |

涵蓋程度是本筆記的判斷。

## 07. 導入順序（14:55）

1. 先加 lint 規則，擋住新的壞模式
2. 清掉既有的壞模式
3. 強化驗證
4. 最後才自動化外層流程

內層迴圈若產出 slop，自動化只會產出更多 slop，也更耗 token。

## 08. 成果數字（講者自述，未獨立查證）

- 團隊前一個月約 11,000 個 PR 進入 production，還原率約 0.5%（13:21、13:54）
- 10 月約 227 人至少貢獻一個 PR（13:54）
- 講者個人前一個月 3,000 個 PR，花了六個月才達到這個程度（0:31、1:35）
- 「70% 的 token 用在驗證」是她引用 Cindy 的說法，她表示與自己的觀察相符（11:47）

## 09. 來源與限制

- 演講：[All Code Is Slop (Except Mine)](https://www.youtube.com/watch?v=O_zcc6Xl12g)，AI Engineer 頻道，2026-11-14 上架，17:31
- 官方文字整理：[ai.engineer](https://ai.engineer/talks/O_zcc6Xl12g-all-code-is-slop-except-mine)
- 七類清單：[X 貼文](https://x.com/poteto/status/2130046873268334977)。內文為人工複製，網址與日期 2026-12-07 來自二手引用，X 無法自動讀取。
- 「7-Layer Deterministic Agent Engineering Checklist」不是原文用語，目前只在 XiaoHu.AI 的文章看到。
- 演講內容依 YouTube 自動字幕整理，可能有聽寫錯誤。時間為所在段落的約略起點，未核對投影片畫面。
