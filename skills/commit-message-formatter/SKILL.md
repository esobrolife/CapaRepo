---
name: commit-message-formatter
description: "依目標儲存庫的提交慣例撰寫或檢查 Git commit message。Use for drafting or checking commit messages. 不用於一般 PR 摘要。"
---

# Commit Message Formatter

1. 確認要提交的儲存庫與本次差異。主專案與子模組分開處理。依使用者指定的範圍或暫存差異撰寫，每則聚焦一項變更。
2. 先讀目標專案 `AGENTS.md` 的提交規則及其引用的分流文件。專案未規定時，才採用該專案已掛載的 `.capa/rules/company.md` 提交格式。兩者皆無時參考同模組近期紀錄，沒有範例就用一句具體的變更摘要。
3. 依規則保留前綴、大小寫、空格及票號格式。依變更目的分類，只用能核實的票號與模組。必要票號不明時指出缺項，草稿可標示佔位，實際提交前須補齊。
4. 預設只交付標題。依要求或專案慣例補充原因與做法。只要求擬稿時不執行提交。
