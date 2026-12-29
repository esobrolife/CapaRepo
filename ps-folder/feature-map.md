# 功能地圖

## knowledge-publishing

- 目標 私人備份和網站發布分開，只有使用者勾選的公開變更會上線。未選文章沿用前次網站版本。
- 入口 私人知識庫的「查看網站」「備份至 GitHub」「發布變更」。可先在本機預覽，首次啟用時核對帳號、Fork 和 Pages，成功後保留原勾選。
- 前置 已連接受信任的 KnowRepo。備份或發布需要 GitHub CLI 與本人帳號。發布流程須先存在於目標 main。
- 路徑 `templates/knowrepo/index.html` 在私人面板載入 `scripts/publishing.js` 和 `scripts/publishing.css`。由 `scripts/project-hub.py` 的 /api/publishing/ 進入 `scripts/publishing.py` 的 dispatch。status 比對文章，visibility 切換標記，preview 可選。setup-review、backup-review 和 review 分別核對啟用、備份和發布。apply 重新驗證後執行。
- 寫入 `scripts/knowledge_site.py` 的 change_visibility 更新私人原稿，備份前 refresh_index 核對索引是否過期，索引由 `templates/knowrepo/scripts/build-index.py` 寫入。Library.select 保留未勾選的上次版本。build 產生預覽和發布檔。備份走 backup_plan、backup，核對私人庫後才提交推送，再比對遠端 main 與本機 HEAD。
- 發布 `scripts/pages_delivery.py` 的 prepare 設定 Fork 和 Pages，deploy 暫存草稿附件並觸發 `.github/workflows/publish-pages.yml`。核對線上 manifest.js 摘要後由 dispatch 更新 private-config/published-site.zip。啟用與重連另寫 publishing.json。
- 失敗 重新核對登入、網站與文章版本。快照不完整或其他裝置發布過時先重新連接。比對未通過時不更新本機發布紀錄。
- 驗證 `python3 -B tests/test_publishing.py -v` 以 GitHub 替身測試選擇、撤下與復原。Chrome 已驗證預覽及勾選操作。官方站已從 main 切換至 Actions，首次部署後逐檔核對 12 個網站檔案與原有 6 篇文章，並確認暫存草稿已清除。

## knowrepo-setup

- 目標 初次使用者在掛載管理建立 GitHub 私人庫、還原自己的私人庫或連接本機 KnowRepo，保留既有資料。
- 前置 安裝 Git。建立及還原另需 GitHub CLI、個人帳號與可寫的同層目錄。連接本機資料夾不需要登入。
- 操作 首次開啟自動詢問，略過後由知識庫或便簽板再次開啟同一個提示。連接成功會前往原本選的頁面。已連接可從「私人庫連接」查看狀態與開啟資料夾。
- 路徑 `scripts/project-hub.html` 載入 `scripts/knowrepo-setup.js`。經 `scripts/project-hub.py` 的 `/api/knowrepo/` 交給 `scripts/knowrepo_manager.py` 的 dispatch。review 核對計畫，apply 重驗後用 install 建立或還原，set_paths 更新 .local.env。
- 成功 重新開啟面板後仍可讀取私人知識庫、便簽板與個人分組。僅建立時推送空白架構。
- 失敗 同名目錄、已存在的遠端、非私人庫、帳號或設定變更都不能直接覆蓋。遠端建庫後若中斷，先核對 GitHub，保留已完成的資料。
- 驗證 `python3 -B tests/test_knowrepo.py -v` 通過。HTTP 面板配合本機 Git 遠端，GitHub 帳號、建庫與權限回應為測試替身。Chrome 實測建立、還原、切換本機資料夾及開啟知識庫和便簽板。
- 結構 make_initial 只取指定範本、閱讀程式和公版分組。建立私人索引時以 `-I -X utf8` 執行 `templates/knowrepo/scripts/build-index.py`，確保 Windows 子程序可以輸出中文。非 UTF-8 預設環境由 test_initial_index_works_with_a_non_utf8_default 覆蓋。接上後由 `scripts/capa_core.py` 合併本機設定。發布另見 knowledge-publishing。

## open-local-pages

- 目標 只記一個網址，就能使用掛載管理、知識庫與便簽板，並在頁面間切換。
- 前置 知識庫與便簽板都需要 KnowRepo。未連接時三個入口都保留，後兩個使用相同的啟用流程。
- 操作 開 `http://127.0.0.1:8766/`，從最上方的切換列換頁。macOS 雙擊過一次 `開啟專案掛載管理.command` 就不必再啟動，掛載管理頁首的「開機後自動啟動」可以關掉，`python3 scripts/web_service.py uninstall` 完全移除。Windows 先執行任一個 `.bat`，沒有這個開關。
- 路徑 `scripts/project-hub.py` 的 site_pages 和 add_site_nav 產生切換列。/knowrepo/ 顯示私人知識庫，/knowrepo/api/ 將便簽操作轉交 `templates/knowrepo/scripts/serve.py` 的 handle_api。
- 啟動 `開啟專案掛載管理.command` 執行 `scripts/web_service.py` 的 open，沒裝過或設定變了就用 install_hub 寫入 `~/Library/LaunchAgents/com.caparepo.hub.plist`，已裝好只重新啟動。launchd 有連線時執行 run。裝不上時改在視窗裡執行 `project-hub.py`，並在頁面說明原因。啟動檔依序找 `python3`、`python`，要 3.9 以上才用，`find_python` 是同一套規則。有設定 `CAPA_HUB_PORT` 時不安裝，免得測試蓋掉裝好的服務。KnowRepo 的 `.command` 由 `serve.py` 帶 `--page` 執行 `project-hub.py`，已有服務在執行就沿用。
- 開關 頁面經 /api/auto-start 進入 `project-hub.py` 的 `switch_auto_start`，由 `web_service.py` 的 `set_auto_start` 搬動設定檔。開啟時放在 `~/Library/LaunchAgents/`，關閉時放在 `~/Library/Application Support/CapaRepo/`，後者登入時不會載入，也用來記住使用者關掉過。只搬檔案，不停掉執行中的服務。在視窗裡執行時打開，由 `project-hub.py` 的 main 讓出埠再安裝，不成功就繼續在視窗裡執行。
- 成功 每一頁都有同一條切換列並標出目前的頁面，深淺色一致。install 會實際開一次頁面，重新開機後網址仍能開。
- Windows 沒有開網址自動啟動，先執行一次 `.bat`，之後同樣只用一個網址。`.bat` 出錯時會停住，讓人看到原因。CI 的 windows 工作會用 `.bat` 實際啟動並切換頁面。
- 失敗 `serve.py` 壞掉時知識庫仍可閱讀，頁面說明原因，修好後重新整理即可。面板本身有錯時網頁顯示原因，外接碟不在時等到接回，紀錄在 `~/Library/Logs/CapaRepo/`。其他網站的請求回 403，隱藏檔不提供。
- 驗證 `python3 -B tests/test_hub_pages.py`、`python3 -B tests/test_web_service.py`，KnowRepo 另跑 `python3 -B scripts/test_notes.py`。
- 更新 改過 `scripts/` 的程式後，重新整理就換成新版，由 `scripts/live_server.py` 在每個請求進來時檢查。處理中的操作由原本的版本做完，新舊兩版共用同一組鎖，`KEEP_ON_UPDATE` 列的資料也會沿用。新程式無法載入時繼續用原本的版本，並在切換列說明。處理請求時才出錯的，頁面顯示原因，修好後重新整理即可。例外是 `live_server.py` 與 `web_service.py`，改過要執行 `開啟專案掛載管理.command`，切換列會提醒，改到 launchd 設定時也會一起重裝。
- 結構 埠由 launchd 佔住時，`.command` 只會要求舊程式結束再開網頁，不會另開一份。來源檢查只有 `project-hub.py` 的 `is_foreign_request` 一份。各頁的固定頁首用 `--site-nav-h` 讓出切換列的高度。深淺色共用瀏覽器的 `capa-knowledge-theme`，`project-hub.html`、KnowRepo 的 `reader.js` 與便簽板都讀它。

## codex-plugin-profiles

- 目標 在同一張表查看本機外掛與版本，調整共用預設或個別目錄開關。
- 前置 Python 3.11 以上，設定目錄由 `scripts/ai_rules.py` 的 `profiles` 列出。共用安裝見下一項。
- 操作 開「Plugins 管理」切換 Codex 外掛，選「跟隨預設」取消例外。新對話讀取變更。
- 路徑 `scripts/project-hub.html` 的 `loadPlugins`、`renderCodexTable` 和 `executePluginAction` 經 `scripts/project-hub.py` 的 /api/plugins 和 /api/plugins/action 進入 `scripts/plugin_manager.py` 的 `list_plugins` 與 `run_plugin_action`。
- 成功 同一個 ID 只顯示一列，個別開關不變更其他目錄，調整預設保留個別例外。
- 失敗 設定錯誤時顯示「讀取失敗」或「待核對」，失效的連結標為「連結異常」。共用寫入失敗會還原已修改的設定。
- 驗證 `python3 -B tests/test_plugin_profiles.py` 和 `python3 -B tests/test_shared_plugins.py` 通過。
- 結構 搜尋 scripts 的外掛設定寫入。個別安裝由 `set_codex_plugin_enabled` 寫入選定目錄，共用開關由 `scripts/codex_plugins.py` 的 `toggle` 透過 `commit_files` 更新各目錄的 config.toml 和私庫設定。讀取時不呼叫 Codex CLI。

## codex-shared-install

- 目標 已選取的 Codex 目錄共用一份第三方外掛與來源，從任何一個目錄請 Agent 安裝或更新。
- 前置 Python 3.11 以上、POSIX 和已設定的私人庫，安裝與更新另需 Codex CLI。先讀 `docs/rules/plugins.md`。
- 操作 用 `scripts/codex_plugins.py` 的 adopt 接管原有安裝，install 安裝，update 更新，status 只讀 `info` 查看共用設定。
- 路徑 同一腳本的 `apply` 核對目錄及衝突，接管時直接讀取既有檔案，僅安裝與更新透過 `stage_plugin` 隔離 CLI。`publish` 備份並替換本機來源、套件及軟連結，`commit_files` 寫入各設定檔與私人清單。
- 成功 各目錄的外掛名稱目錄指向相同內容，更新後仍保留個別開關。
- 失敗 有衝突先停止，寫入中途出錯時逆序還原。完成的操作可從輸出的備份位置比對復原。
- 驗證 `python3 -B tests/test_shared_plugins.py` 通過，未安裝 Codex CLI 時跳過實際安裝案例。
- 結構 搜尋 scripts 的 plugin add、config.toml 和連結寫入。面板開關見上一項。未受管的目錄仍可能由原生 CLI 或 `scripts/plugin_manager.py` 的 `run_plugin_action` 個別安裝。
