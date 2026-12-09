# 知識條目標準格式參考（Note Format Specification）

## YAML Frontmatter（必填欄位）

```yaml
---
title: 文章標題
category: 30-resources
tags: [tag1, tag2]
updated: 2026-12-09
summary: 一句話摘要（會顯示在總覽卡片與 _index.md）
interactive: false
visibility: private
---
```

## 目錄結構

```text
<category>/<slug>/
├── note.md        # AI 檢索主檔
├── index.html     # 人類互動閱讀頁
└── assets/        # 圖片（PNG/JPG/WebP/SVG）或原始數據檔（選用）
```

## HTML 頁面骨架（離線可用）

- 共用資源相對路徑：
  - 若位於 `<category>/<slug>/index.html`（深度 2）：使用 `../../shared/reader.css`、`../../shared/reader.js`、`../../shared/vendor/chart.umd.min.js`、`../../index.html`。
  - 若位於 `<category>/<subtopic>/<slug>/index.html`（深度 3）：使用 `../../../shared/...` 與 `../../../index.html`。
- 圖表規範：
  - 禁止依賴外部 CDN，統一使用本地 `shared/vendor/chart.umd.min.js`。
  - 互動滑桿請使用原生 `<input type="range">` 搭配即時顯示數值與說明文字，確保在手機與桌機瀏覽器都能直接操作。
