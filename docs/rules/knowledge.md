# 知識庫產出與閱讀規範（所有 Agent 自動遵守）

當使用者與任何 Agent 討論完知識、研究報告、技術筆記或試算分析，並決定寫入知識庫時，Agent **必須**遵守以下規範（無須使用者重複提醒）：

## 1 資料夾分類（簡化版 PARA）
- `00-inbox/`：尚未歸類的靈感、剪藏、草稿
- `10-areas/`：長期持續累積的領域主題（如 `finance/`、`ios/`、`ai-agents/`）
- `20-projects/`：有明確終點的專案相關筆記
- `30-resources/`：外部參考資料、文章摘要、方法論指南
- `40-archive/`：已完成或過時的封存筆記

## 2 雙檔並存結構（人機雙棲）
每篇知識獨立成一個語意化小寫連字號資料夾（例如 `30-resources/home-repo-pattern/`），內含：
1. **`note.md`**（給 AI 快速檢索與維護的主檔）：
   - 檔頭必須包含標準 YAML Frontmatter（`visibility` 預設一律為 `private`，避免誤公開）：
     ```yaml
     ---
     title: 標題
     category: 30-resources
     tags: [tag1, tag2]
     updated: YYYY-MM-DD
     summary: 一句話摘要（會顯示在總覽卡片與 AI 索引中）
     interactive: false
     visibility: private
     ---
     ```
2. **`index.html`**（給人類舒適閱讀的互動網頁）：
   - 必須套用知識庫共用樣式 `shared/reader.css` 與共用腳本 `shared/reader.js`（依目錄深度使用正確相對路徑，例如 `../../shared/reader.css`）。
   - 頂部必須提供「← 返回知識庫總覽」連結（指向根目錄 `index.html`）。
3. **`assets/`**（選用）：
   - 存放該篇知識使用的圖片（PNG/JPG/WebP/SVG）或原始資料檔，HTML 以相對路徑 `./assets/...` 引用。

## 3 圖文、圖表與互動要求
- **圖文搭配**：有適合的圖檔或架構圖時直接嵌入 `assets/` 圖片或乾淨的 SVG，不只以純文字畫圖。
- **數據視覺化**：有統計數據或比較結論時，優先使用本地版 Chart.js（`shared/vendor/chart.umd.min.js`）製作圖表，搭配結構化表格與列表，確保 **100% 離線可瀏覽**。
- **互動元件**：遇到適合參數試算或情境模擬的主題（例如 EPS × PE 試算股價、報酬率試算、方案比較），主動在 `index.html` 加入原生 HTML/JS 互動元件（如 `<input type="range">` 滑桿即時連動計算結果），並於 Frontmatter 標記 `interactive: true`。

## 4 自動更新總覽入口、公開同步與漸進式揭露
- 每次新增、修改、搬移或刪除知識後，確認知識庫與公庫目錄均有效。匯出會重建目的分類目錄，先保護未保存的更動，必要時用全新隔離目錄預演。確認後執行下列命令。
  ```bash
  python3 "${KNOWLEDGE_DIR:?}/scripts/build-index.py" &&
  python3 "${KNOWLEDGE_DIR:?}/scripts/export-public.py" "${CAPA_REPO_DIR:?}/knowledge"
  ```
  核對總覽入口資料 `manifest.js`、純文字索引 `_index.md`，以及將標記 `visibility: public` 的知識同步至 `CapaRepo/knowledge/`。
- 使用者亦可在瀏覽器透過 `開啟知識庫.command` 打開總覽頁，直接點擊卡片上的「公開／私人」開關一鍵切換並自動同步。
- **漸進式檢索**：日常寫程式不預設載入整個知識庫；需要查詢知識時，先讀 `${KNOWLEDGE_DIR}/_index.md` 定位，再只讀取需要的 `note.md`。
