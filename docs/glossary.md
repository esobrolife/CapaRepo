# 術語表（Glossary）

| 術語 | 說明 |
| :--- | :--- |
| **Home Repo (`CapaRepo`)** | 公開版共用設定倉庫，集中管理通用 Agent 規則、公開 Skills 與掛載腳本。 |
| **Private Repo (`Knowledge`)** | 私人版控倉庫，存放個人知識庫、私人專案清單、私人 Skills 與公司補充規則。 |
| **Profile (`default` / `company`)** | 執行 `setup-links.sh` 時的掛載套餐開關；預設不含公司流程（如 `bmad`），加 `company` 才會額外掛載。 |
| **雙檔並存** | 每篇知識同時維護 `note.md`（供 AI 檢索）與 `index.html`（供人互動閱讀），並以 `build-index.py` 自動更新總覽入口。 |
| **SSOT** | Single Source of Truth，單一真相來源；同一份規範只維護一個主檔，其他位置透過連結或引入引用。 |
