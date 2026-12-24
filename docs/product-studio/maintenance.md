# Product Studio 維護指南

讀者是準備調整工作流程的 AI 或維護者。[使用手冊](README.md)列出對使用者承諾的操作。[互動手冊](index.html)僅在瀏覽器產生指令，不讀取專案、執行程式或記錄使用者輸入。

## 從哪裡找主檔

1. 從目標專案掛載的 `.capa/rules/base.md` 核對實體總庫。先讀本庫 [通用規則](../rules/base.md) 和[編碼慣例](../coding-standards.md)。修改技能或分組前，在本庫執行 `python3 -B scripts/read_rules.py <目標專案> --topic skills`。只有要調整防錯標準時才加 `--topic checks`。
2. 依查核結果定位私庫。以 `PRIVATE_REPO_DIR` 代表已核對的私庫位置。不要執行環境設定檔，也不要把本機路徑、私人清單、專案案例、密鑰或技能原文寫回公庫。若只有公庫，仍可維護使用手冊，請明列未比對的私人實作。
3. 分開核對兩庫的 HEAD、暫存區、未提交修改及專案現有掛載。編輯主檔，保留無關差異。用執行環境的既有授權決定是否同步、提交與交付。

## 結構與責任

| 層次 | 主檔或入口 | 修改時核對 |
|---|---|---|
| 常駐原則 | 本庫 `docs/rules/base.md`、`docs/coding-standards.md` | 跨專案通用的決策才放進常駐規則 |
| 技能來源 | 私庫 `private-skills/product-<名稱>/SKILL.md` | 正文決定行為，`agents/openai.yaml` 決定介面名稱與範例。參考檔按需載入 |
| 組合入口 | 私庫 `private-skills/product-studio/SKILL.md` | 接住整套委託、判斷增減、依序讀取所選正文、交接同一份範圍與證據 |
| 順序與預設 | 入口內 `references/routes.json` | `order` 為唯一順序，`presets` 保存起點、終點與預設子集合。`scripts/route.py` 是唯讀的排序與參數檢查器 |
| 分組與實際掛載 | 私庫 `private-config/bundles.json`、目標的 `.capa/linked-manifest.txt` | 分組決定可用能力。掛載順序和顯示順序都不控制執行順序 |
| 防錯與驗收 | 本庫 [P0～P2](../development-checks.md)、[提交前檢查](../implementation-check.md)、[交付檢查](../feature-check.md) | 盤點、驗證攔截效果、實際執行與核對證據各自獨立。專案的命令與輸入留在當地 |
| 說明 | 本目錄 README、index.html、maintenance.md，私庫 `private-skills/README.md` | 同步名稱、範例、階段及終點。對外只描述操作介面 |

個人 `default` 提供 sysarch、setup、fm-refactor、build 與 qa。另選 `product-studio` 分組才提供入口、discovery、design 與 planner，該分組仍列出 fm-refactor、build 與 qa。`$product-studio` 是交給 Agent 的技能名稱。同名分組用來管理掛載。勿在公版分組中加入私人技能。

## 一次委託如何運作

- 一次委託由同一 Agent 在同一任務內接續各階段。沒有背景服務。排序程式只輸出技能名稱。每個階段的正文和實際產出才決定成功。單支 Skill 必須可以獨立使用，避免遞迴啟動入口。
- **順序**　Discovery 確認成果與反例 → Sysarch 定義契約與邊界 → Design 具體化操作 → Planner 依範圍與設計分期 → Setup 選檢查 → FM Refactor 沿功能地圖收斂結構（預設不選，`refactor` 模式才以它為起點）→ Build 寫入實作、功能地圖與局部測試 → QA 從正式入口驗收。背景工作可略過操作設計。新產品已有需求也先核對 Discovery。
- **調整**　選預設，再套用委託範圍與專案證據。依序取需要的階段，不因指定次序改變依賴。加入或跳過的決定與依據留在任務中。`--through` 可提前結束，`plan` 最晚到 Planner。以 QA 結束的整套交付需包含 Build，`refactor` 以 FM Refactor 代替。單純驗收由獨立 QA 處理。
- **結構觀察**　Build 建圖時依 `product-fm-refactor/references/path-review.md` 寫「結構」，只診斷。改結構由 FM Refactor 另開一批。前者需要現況當基準，兩者不可同時進行。
- **狀態**　使用既有規格或功能地圖，保留需求識別、已確定範圍、實際版本、驗收輸入、觀察到的結果和未知。未接通不宣告完整通過。發現缺陷就在原委託內修正並重驗失效路徑，已有效的階段不重跑。中斷時記錄下一個可執行點，重開對話先查證。
- **權限**　只規劃時不改產品。專案有既定開發與交付流程時沿用。Setup 可先盤點，未另行授權不安裝 Hook 或變更 CI。單一入口不增加外部權限。

## 個人專案追蹤

追蹤功能只屬於個人 Product Studio。公司專案與已有指定管理流程的專案保留原流程。不改共通規則、Git Hook、CI 或公版分組。從私庫 `private-skills/product-studio/` 讀 `references/control.md`。以目標專案根為工作目錄，從已安裝的入口執行 `python3 -I -B .agents/skills/product-studio/scripts/project-check.py path`。多版本加 `--key`。數字一律來自已核對的輸入，頁面是本機快照。

| 責任 | 來源 |
|---|---|
| 範圍與任務 | Planner 定義可驗收成果及依賴，只拆本輪。入口負責寫入。`project_model.py` 檢查任務、版本證據欄位、明示限制及 GitHub 快照格式 |
| 驗收 | `scripts/project-check.py` 核對版本和報告，`scripts/project_scopes.py` 管理範圍相依、工作日上限、停滯及進度。按必要驗收判定，沒有自動優先分數 |
| 顯示 | `assets/dashboard.html` 只取核對過的顯示欄位。按 `task.scope` 找 `roadmap.scopes`，用 ID 解相依。篩選不影響整體分母，詳情帶入已關聯的 GitHub 快照 |
| 階段紀錄 | 階段紀錄只追蹤執行結果。`projects/<key>/project-state.json` 保存基準、現況與歷史。v1–3 查核原始摘要後唯讀轉換，下一次更新才寫 v4 |

**判定依據**　先看共通編碼慣例與專案規則。Agent 負責核對 Feature Map、架構邊界、暫存快檢、PR 單一目的及 GitHub 最新狀態。工具只讀本機，不執行報告中的命令。Task 依實際 Git 版本、目標與必要案例判定。Scope 需必要工作與整合證據，可沿用專責 QA 任務。最後以候選版完整 QA 及交付條件核對 `ready`。上次成功或 PR 合併都不能補缺漏。資料格式與限制以私庫入口 `references/control.md` 為準。

`check` 唯讀，`render` 可重建快照。回傳 3 表示有限制，紀錄仍可能已保存。回傳 2 先核實主檔版本。回傳 0 仍須讀 `ready`、`attention` 與 `gaps`。本機報告無法保證來源真偽、完整影響面或驗收語意。

**驗收方式**　先做修改範圍的單元檢查。整合驗證依委託另行安排。在隔離目錄執行 `python3 -I -B evals/test_control.py`，分別記輸入、預期、實際、證據與缺口。檢查空口結案、驗後改碼、跨功能 PR、共用模組變更、合併後驗證失敗、局部修錯重驗範圍、超出上限續作。對照正常交付能否通過、沒有 GitHub 時能否本機完成，以及歷史、穩定編號、公司排除與看板篩選。驗證被擋和誤擋都要記錄，依可重現缺口決定是否加規則。不要複製真實專案資料。

## 階段紀錄

以專案根目錄為工作目錄，從已核對的 `.capa/rules/base.md` 實體檔往上三層取得 `CAPA_ROOT`。共用工具是 [stage_log.py](../../scripts/stage_log.py)，使用 Python 3.9 以上。以下是用法示例，只在實際開工時寫入。

```sh
LOG="$CAPA_ROOT/scripts/stage_log.py"
RUN=$(python3 -I -B "$LOG" begin fix build qa)
python3 -I -B "$LOG" mark "$RUN" build ok "通過局部測試" --next qa
python3 -I -B "$LOG" mark "$RUN" qa blocked "測試環境未就緒" --cause environment
python3 -I -B "$LOG" mark "$RUN" qa running
python3 -I -B "$LOG" mark "$RUN" qa ok "續驗通過"
python3 -I -B "$LOG" check "$RUN"
```

- **開工**　`begin 模式 階段…` 一次列出實際選擇的有序短名，第一段自動記為 `running`，其餘待開始。單用可寫 `begin single sysarch`。整套由入口單一寫入，每個獨立任務一個 ID。開始下一段時用 `--next` 或另記 `running`。同一階段重試會保留前次結果。若上次仍在 running，先查明是否真的中斷。仍在原任務就接續，已中斷則以 blocked 記原因後重試。計畫增減時先收尾或註明受阻，再為調整後的剩餘工作開新 ID，交接兩者。
- **結果**　`ok` 表示完成當段職責，`reused` 沿用、`skipped` 略過要指出依據。`failed` 指實際失敗，`blocked` 指缺件受阻，兩者須加 `--cause`。原因選 `scope`、`decision`、`dependency`、`environment`、`design`、`code`、`test`、`tool`、`unknown`。結果附 1 至 48 字去識別短句，必要時加本機工作代號。只寫觀察與卡點。禁貼輸入、命令、絕對路徑、原始輸出、個資、憑證及內部細節。
- **查詢**　`show ID` 顯示時間、階段、耗時、結果及未結束項。省略 ID 只看最後更新的一次，續作先核對 ID 與實際證據。`check ID` 遇待開始、執行中、失敗或受阻回傳非零。它只核對紀錄收尾，不證明產品通過。`report` 依階段彙整本專案有紀錄的任務、曾失敗、受阻、重試及原因，各欄可重疊。同一任務反覆失敗只算一次。未結束可能是中斷。經過時間包含等待，不能直接當工時。
- **儲存**　`path` 查實際位置。優先使用 Git 已排除的 `.capa/product-studio/`，未受保護或無 Git 時，於 `XDG_STATE_HOME` 或 `~/.local/state` 以專案路徑摘要分隔，已有外部紀錄就沿用。每個 ID 一個 JSONL，首行為範圍，每次嘗試一行。只在本機保存。不得提交或為日誌改掛載、Git 排除設定與 Hook。純唯讀、禁止寫檔、無權限或無工具時，僅在回覆列階段狀態與未保存原因，不假報已留存。只問紀錄不啟動新流程。
- **重測**　在 CapaRepo 執行 `python3 -B -m unittest discover -s tests -p test_stage_log.py`，另驗單支啟動、整套交接、未完成續作和禁止寫檔。

## 修改與驗證

1. **先找改動歸屬。** 改單支能力先改其正文或參考檔。改順序、預設或新階段先改路由表，檢查排序程式和入口敘述。改名同步處理資料夾、frontmatter、提示詞、讀取入口、個人分組、掛載與兩份索引。舊 `development-setup` 已由 `product-setup` 接手，勿建立兩份主檔。
2. **驗設定。** 在已配置個人分組的私庫，從 `private-skills/product-studio/` 執行以下命令。以 `CAPA_ROOT` 指向已核對的 CapaRepo 根目錄，測試才會比對互動手冊與路由表。未提供此變數時會清楚標示略過這一項。另用本機 Skill 驗證器逐支檢查名稱、描述、介面資料和連結。若變更預設，對照互動手冊的 `data-stages`、按鈕行為與複製出的指令。未同步手冊會令使用者收到錯誤的授權範圍。

```sh
python3 -I -B scripts/route.py new
python3 -I -B scripts/route.py feature --include design --include sysarch --through planner
python3 -I -B scripts/route.py fix
python3 -I -B scripts/route.py refactor
CAPA_ROOT="/path/to/CapaRepo" python3 -I -B evals/test_routes.py
```

3. **驗實際行為。** 在可丟棄的本機目錄給一次完整委託。空目錄做可操作首版並從正式入口驗正常與錯誤。既有缺陷要重現、修復、驗相鄰路徑。另驗純規劃沒有產品寫入、單項不啟動其他階段、缺件不假報、續作保留有效結果。自動化排序通過不能代替這些測試。
4. **同步與回退。** 依[掛載規則](../rules/mounts.md)保留各專案所選分組，先比較是否會順帶改到其他技能。僅更新授權範圍。查 manifest、三組連結、受管實體副本、Git 本機排除設定及原有 Hook。檢查全新對話是否可見。需回退時恢復本次的技能、個人分組及文件版本，再按原範圍同步，避免重設整個工作樹。
