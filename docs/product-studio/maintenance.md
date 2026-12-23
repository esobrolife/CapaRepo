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

個人 `default` 保留 sysarch 與 setup。另選 `product-studio` 分組才提供入口、discovery、design、planner、build 與 qa。`$product-studio` 是交給 Agent 的技能名稱。同名分組用來管理掛載。勿在公版分組中加入私人技能。

## 一次委託如何運作

- 一次委託由同一 Agent 在同一任務內接續各階段。沒有背景服務。排序程式只輸出技能名稱。每個階段的正文和實際產出才決定成功。單支 Skill 必須可以獨立使用，避免遞迴啟動入口。
- **順序**　Discovery 確認成果與反例 → Sysarch 定義契約與邊界 → Design 具體化操作 → Planner 依範圍與設計分期 → Setup 選檢查 → Build 寫入實作、功能地圖與局部測試 → QA 從正式入口驗收。背景工作可略過操作設計。新產品已有需求也先核對 Discovery。
- **調整**　選預設，再套用委託範圍與專案證據。依序取需要的階段，不因指定次序改變依賴。加入或跳過的決定與依據留在任務中。`--through` 可提前結束，`plan` 最晚到 Planner。以 QA 結束的整套交付需包含 Build。單純驗收由獨立 QA 處理。
- **狀態**　使用既有規格或功能地圖，保留需求識別、已確定範圍、實際版本、驗收輸入、觀察到的結果和未知。未接通不宣告完整通過。發現缺陷就在原委託內修正並重驗失效路徑，已有效的階段不重跑。中斷時記錄下一個可執行點，重開對話先查證。
- **權限**　只規劃時不改產品。專案有既定開發與交付流程時沿用。Setup 可先盤點，未另行授權不安裝 Hook 或變更 CI。單一入口不增加外部權限。

## 修改與驗證

1. **先找改動歸屬。** 改單支能力先改其正文或參考檔。改順序、預設或新階段先改路由表，檢查排序程式和入口敘述。改名同步處理資料夾、frontmatter、提示詞、讀取入口、個人分組、掛載與兩份索引。舊 `development-setup` 已由 `product-setup` 接手，勿建立兩份主檔。
2. **驗設定。** 在已配置個人分組的私庫，從 `private-skills/product-studio/` 執行以下命令。以 `CAPA_ROOT` 指向已核對的 CapaRepo 根目錄，測試才會比對互動手冊與路由表。未提供此變數時會清楚標示略過這一項。另用本機 Skill 驗證器逐支檢查名稱、描述、介面資料和連結。若變更預設，對照互動手冊的 `data-stages`、按鈕行為與複製出的指令。未同步手冊會令使用者收到錯誤的授權範圍。

```sh
python3 -I -B scripts/route.py new
python3 -I -B scripts/route.py feature --include design --include sysarch --through planner
python3 -I -B scripts/route.py fix
CAPA_ROOT="/path/to/CapaRepo" python3 -I -B evals/test_routes.py
```

3. **驗實際行為。** 在可丟棄的本機目錄給一次完整委託。空目錄做可操作首版並從正式入口驗正常與錯誤。既有缺陷要重現、修復、驗相鄰路徑。另驗純規劃沒有產品寫入、單項不啟動其他階段、缺件不假報、續作保留有效結果。自動化排序通過不能代替這些測試。
4. **同步與回退。** 依[掛載規則](../rules/mounts.md)保留各專案所選分組，先比較是否會順帶改到其他技能。僅更新授權範圍。查 manifest、三組連結、受管實體副本、Git 本機排除設定及原有 Hook。檢查全新對話是否可見。需回退時恢復本次的技能、個人分組及文件版本，再按原範圍同步，避免重設整個工作樹。
