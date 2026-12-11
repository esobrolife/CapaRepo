---
name: eso-knowledge-author
description: 將討論結果、研究筆記、技術指南或數據分析整理為「人機雙棲」知識條目（note.md + 互動式 index.html），並自動更新知識庫總覽入口。當使用者要求「寫進知識庫」、「整理成知識頁」、「建立互動知識筆記」或「更新知識庫」時使用。
---

# Knowledge Author Skill

將任意技術討論、讀書筆記、方法論或數據試算，轉換成符合本系統規範的雙檔知識條目（AI 好檢索的 `note.md` ＋ 人類好閱讀的互動式 `index.html`）。

## 1. 定位知識庫路徑（鬆耦合降級設計）

1. 先依序檢查當前專案的 `.capa/.local.env`、`CapaRepo/.local.env` 或環境變數中的 `KNOWLEDGE_DIR`。
2. **若已設定 `KNOWLEDGE_DIR` 且目錄存在**：
   - 先讀取 `${KNOWLEDGE_DIR}/_index.md`，確認是否已有相關主題避免重複。
   - 依 PARA 分類（`00-inbox`、`10-areas`、`20-projects`、`30-resources`、`40-archive`）決定存放位置。
3. **若未設定 `KNOWLEDGE_DIR`**（例如他人下載了公開版 `CapaRepo`）：
   - 詢問使用者輸出目錄，或直接於當前工作目錄建立 `<slug>/note.md` 與 `<slug>/index.html`，確保可獨立運作。

## 2. 產出步驟

詳細格式請參閱 `references/note-format.md`：

1. 建立語意化小寫連字號資料夾 `<category>/<slug>/`（有圖檔或資料檔時一併建立 `assets/`）。
2. 撰寫 `note.md`：包含完整 YAML Frontmatter（`title`、`category`、`tags`、`updated`、`summary`、`interactive`）與結構化 Markdown 內容。
3. 撰寫 `index.html`：
   - 引入共用樣式與腳本（`shared/reader.css`、`shared/reader.js`，路徑依目錄深度計算，例如 `../../shared/reader.css`）。
   - 頂部放置返回總覽入口按鈕（`../../index.html`）。
   - 有圖檔時直接嵌入 `./assets/...`；有數據比較時使用本地版 `shared/vendor/chart.umd.min.js` 繪製圖表並搭配表格。
   - 適合參數試算的主題（如估值滑桿、情境模擬），主動加入原生 HTML/JS 互動元件，並將 Frontmatter 的 `interactive` 設為 `true`。
4. **同步總覽與索引**（若位於知識庫內）：
   ```bash
   python3 "${KNOWLEDGE_DIR}/scripts/build-index.py"
   ```
   確認指令成功執行且無錯誤。
