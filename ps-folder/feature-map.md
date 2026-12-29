# 功能地圖

## open-local-pages

- 目標 直接開網址就能使用掛載管理、知識庫與便簽板，不必先執行 `.command`。
- 前置 macOS，執行過一次 `python3 scripts/web_service.py install`。知識庫與便簽板另需在 `.local.env` 設定 `PRIVATE_REPO_DIR`。
- 操作 開 `http://127.0.0.1:8766/`、`http://127.0.0.1:8765/` 或 `http://127.0.0.1:8765/00-inbox/board/`。`uninstall` 移除。
- 路徑 `scripts/web_service.py` 的 install 寫入 `~/Library/LaunchAgents/com.caparepo.*.plist`，launchd 有連線時執行 run，載入 `scripts/project-hub.py` 或 KnowRepo 的 `scripts/serve.py`。
- 成功 install 會實際開一次頁面並列出網址，重新開機後網址仍能開。
- 失敗 裝不起來就移除並說明原因。伺服器程式有錯時網頁顯示原因，外接碟不在時等到接回，紀錄在 `~/Library/Logs/CapaRepo/`。其他網站的請求回 403。
- 驗證 `python3 -B tests/test_web_service.py`
- 重啟 改過伺服器程式後，執行 `開啟專案掛載管理.command` 或 `開啟知識庫.command` 立即載入新版。便簽板分頁開著時不會閒置，不會自己更新。
- 結構 埠由 launchd 佔住，`.command` 只會要求舊程式結束再開網頁，不會另開一份。來源檢查在 `scripts/project-hub.py` 與 KnowRepo 的 `scripts/serve.py` 各有一份，兩邊各有測試。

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
