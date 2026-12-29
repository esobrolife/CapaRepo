# KnowRepo

這是你的私人知識庫。從 CapaRepo 的掛載管理面板開啟「知識庫」或「便簽板」。兩個資料夾並列時，也能雙擊本庫的啟動檔。換機後請從 CapaRepo 選「從 GitHub 還原」，或選「連接本機 KnowRepo」指定這個資料夾。

## 知識與便簽

筆記依用途放在 `00-inbox`、`10-areas`、`20-projects`、`30-resources` 或 `40-archive`。每篇使用獨立資料夾，保留 `note.md` 與 `index.html`。執行 `python3 scripts/build-index.py` 更新總覽及 `_index.md`。便簽資料在 `00-inbox/board`。

筆記預設私人。從面板切換公開標記後，按「發布變更」勾選要發布、更新或撤下的文章，預覽並確認。未勾選項目沿用原先網站版本。首次使用依提示連接自己的 GitHub Pages。不要把私人附件放進公開文章的 assets 目錄。

「備份至 GitHub」會提交並推送私人庫，包含 private-config 內的發布設定及上次網站快照。備份和發布各自獨立。

## 個人設定

私人技能放在 `private-skills/`，個人分組、專案與外部來源清單放在 `private-config/`。專案路徑與工具安裝因機器而異，換機後請核對路徑並重新掛載。不要將登入資訊或私鑰加入版本控制。
