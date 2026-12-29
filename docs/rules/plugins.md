# Codex 共用外掛

使用者可以在任一已選取的 Codex 目錄請 Agent 搜尋、安裝或更新第三方 Plugin。由 Agent 執行總庫腳本，面板不用開著。搜尋本身不會安裝。先核對原始碼來源、插件 ID、權限與所需的連線，僅安裝使用者要的項目。單獨的 Skill 依 [Skills 規則](skills.md) 處理。

## 從 Agent 操作

從總庫執行下列指令，或將腳本改成總庫內的絕對路徑。執行前先看 status，別把目前的 CODEX_HOME 當成全部目錄。

```sh
python3 -B scripts/codex_plugins.py status
python3 -B scripts/codex_plugins.py install demo@sample --source owner/repo
python3 -B scripts/codex_plugins.py install another@sample
python3 -B scripts/codex_plugins.py update demo@sample
python3 -B scripts/codex_plugins.py adopt demo@sample
```

- 範例名稱請換成實際名稱。新來源可填 GitHub owner/repo 或可信任的本機來源根目錄。已共用來源可省略。腳本用隔離的 CODEX_HOME 呼叫 Codex CLI 解析指定的外掛。更新會重新取得來源及指定的外掛，保留個別開關。
- 第一次使用時在指令最後加上已選定的目錄，例如 `--profiles .codex .codex-work`。需 Python 3.11 以上、支援檔案鎖及目錄軟連結的 POSIX 系統與已連接的私人庫。只管理使用者選定的目錄。執行時需能寫入這些目錄、本機共用區及私人設定。無法寫入就說明原因，不改用單一目錄安裝。
- 若曾直接用原生 CLI 安裝，面板仍可看見個別安裝。已設定且只在一個目錄安裝的 GitHub 來源可用 adopt 接管，允許一次列多個 ID。遇到同名來源或重複副本先核對，不覆寫。額外加上 `--dry-run` 可先驗證，安裝或更新時仍會在暫存區取得套件。
- 若使用者只想暫停某個目錄的外掛，請切換該目錄開關。不要刪除共用目錄、用原生 remove 拆掉連結或把整個 cache 做成連結。OpenAI 內建、遠端帳號與工作區外掛交由原工具管理。

## 位置與核對

- 本機共用區是 `~/Library/Application Support/CapaRepo/codex/`。marketplaces 放來源，plugins 放每個外掛的版本目錄。各設定目錄的 `plugins/cache/<來源>/<外掛>` 連結到共用外掛，config.toml 記錄本機來源與實際開關。
- `PRIVATE_REPO_DIR/private-config/codex-plugins.json` 記錄共用範圍、來源、預設及例外。不放登入資訊。外掛 ID 含 Marketplace 名稱。安裝後查看面板、核對各目錄連結與版本，再開啟新對話使用。
- 安裝、接管和更新時會在共用區的 backups 下保留更換前的項目。若發生寫入錯誤會嘗試原路還原。備份含完整本機設定，限本人保管，不提交。要回復已完成的操作時先停止相關寫入，確認該次輸出的備份位置。將本次新增的連結移開，依備份內相對於家目錄的原路徑還原來源與套件。比對各目錄名加上 `-config.toml` 的備份，只還原受影響的表格，保留之後的其他變更。私人設定檔如有舊版則比對 `private-config-codex-plugins.json`，首次建立則移除該次新增的設定。核對所有目錄後再整理備份。
