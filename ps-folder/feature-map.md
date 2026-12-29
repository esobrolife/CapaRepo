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
