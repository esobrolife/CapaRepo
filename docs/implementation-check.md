# 本機提交前檢查

在信任的專案裡，用一個 Git `pre-commit` 執行快速檢查。先對照現有工具跑一個錯例和一個正常樣本，再決定要強制哪幾項。完整建置、跨服務測試及 E2E 留在功能接通後。這支工具不執行推送、不修改工作樹、不安裝其他 Hook。

**最小設定**

需要 Git、Python 3.10 以上及能執行 shell Hook 的環境。從目標專案根目錄執行，`CAPA_ROOT` 指向可信任的工具版本。設定與 Hook 由同一個本機倉庫的所有 worktree 共用。其他 clone、子模組和其他專案要各自決定是否啟用。

```sh
local_dir="$(git rev-parse --git-common-dir)/capa-checks"
mkdir -p "$local_dir"
```

在 `$local_dir/checks.json` 建立本機清單。若已有設定，保留原有內容並逐項確認。以下範例只需 Python 標準函式庫，會攔截憑證檔、指定的產物與暫存 Python 程式的語法錯誤。

```json
{
  "forbid": ["shots/*"],
  "checks": [
    {
      "name": "Python syntax",
      "paths": ["*.py"],
      "command": ["{python}", "-I", "-B", "-m", "py_compile", "{file}"]
    }
  ]
}
```

```sh
python3 -I -B "$CAPA_ROOT/scripts/check_implementation.py"
python3 -I -B "$CAPA_ROOT/scripts/check_implementation.py" --install
```

第一行手動試跑，第二行啟用。若已設定 `core.hooksPath`、掛鉤目錄為連結或已有其他 `pre-commit`，工具會保留原狀。已有管理器時，可從原有入口呼叫第一行並傳遞非零退出碼。安裝後用 `git hook run pre-commit` 核對實際入口。移動工具或 Python 前，先以原安裝環境執行 `python3 -I -B "$CAPA_ROOT/scripts/check_implementation.py" --uninstall`。只會移除內容相符的掛鉤，保留設定。

**按修改範圍選命令**

- `forbid` 和 `paths` 對完整相對路徑做區分大小寫的 fnmatch 比對，`*` 可跨目錄。禁止清單只比對新增或修改後的檔名，允許移除。內容洩漏仍需搭配適用的掃描工具。
- 工具固定擋下常見憑證檔名，並放行 `.example` 這類範本，專案不必重複列。不論檔名，新加入的私鑰與已填值的權杖欄位也會擋，占位文字與原本就在的內容不受影響。新增的檔案若已被暫存版 `.gitignore` 排除也會擋。確實要提交的例外列在 `allow`，格式同 `forbid`。`forbid` 只補忽略清單沒有的產物，並優先於 `allow`。
- 逐檔模式只讀新增、改名或修改後的檔案。`{file}` 是暫存版本的相對路徑。需要與既有問題比對時，`{old}` 提供原始內容的臨時路徑，`{previous}` 提供 Git 判定的舊檔名。新增檔案兩者皆為空字串。
- 群組模式列出 `inputs` 的相對檔名，任何一項有變動就執行一次，另可用 `paths` 加入觸發條件。只取出 `inputs`，應列齊會讀取的原始碼、測試和設定。刪除或改名導致必要輸入消失時要確認新的檢查範圍。兩種模式都只支援普通檔案，使用 Git 儲存的原始內容，沒有展開 LFS、子模組或連結。
- `command` 是參數陣列，`{python}` 沿用啟動直譯器，`{local}/` 可引用本機檢查目錄的自訂執行器。其餘替換符須各自佔一個參數。檢查要看同一次提交的其他檔案時，傳入 `{git_dir}`、`{base}` 與 `{tree}`，用 `git --git-dir <git_dir> show <tree>:<路徑>` 讀暫存版本，`{base}` 是修改前的版本。不要自行讀 `HEAD` 或索引，那可能是別的版本。每次命令在獨立暫存目錄執行，限時 90 秒。不要把機密值寫進參數。命令與測試具有目前使用者的權限，僅在信任來源與暫存程式碼時啟用。
- 測試要列出 `cases` 與 `{report}`。工具會檢查新產生的 JUnit XML，每一組 `[classname, name]` 必須恰好通過一次。只靠命令退出碼無法識別漏跑。以下範例需要環境已安裝 pytest，實際名稱請以該執行器輸出為準。

```json
{
  "name": "Save",
  "inputs": ["store.py", "test_store.py"],
  "command": ["{python}", "-B", "-m", "pytest", "-q", "--junitxml", "{report}", "test_store.py"],
  "cases": [["test_store", "test_failed_save_preserves_value"]]
}
```

檢查命令以 0 表示通過，1 表示違規，77 表示未驗證，其餘視為執行異常。77 只在檢查確定自己無法判斷、又不該擋下提交時使用，例如修改前的版本就跑不起來，並印出原因。不要改回 0，那會被算成通過。列有 `cases` 的檢查回 77 時不核對報告。

工具的退出碼 0 表示沒有發現違規，可以提交，結尾會列「N 項通過，M 項未驗證」與未驗證的名稱，或說明沒有命中命令。未驗證的項目這次沒有保護。1 代表違規或命令失敗，2 代表缺件、證據不足或執行異常。後兩者都會中止此次提交。使用者可以略過本機掛鉤，未選到的路徑、測試斷言是否有效、整個產品是否可交付仍須另行判斷。候選提交的功能地圖核對見[交付檢查](feature-check.md)。

## staged-checks

- 目標 在本機提交前攔下已設定的錯誤，保留未暫存部分。
- 前置 已核對命令、檔案觸發範圍與必跑案例。Git 使用本次提交的索引。
- 操作 先暫存錯誤版本，在工作目錄修正但不重新暫存，執行檢查。再反向操作。
- 路徑 `scripts/audit_checks.py` 的 audit 盤點觸發範圍，`scripts/probe_check.py` 的 probe 比對隔離樣本。`scripts/check_implementation.py` 的 verify 依 HEAD 和暫存樹選取命令，`scripts/check_test_cases.py` 的 check 核對本輪必要案例。
- 成功 只依本次準備提交的版本判定。未暫存修改保留在原處。未驗證另外列出，不計入通過。
- 失敗 命令失敗、必要案例缺失或重複、執行中版本改變時阻止提交。
- 驗證 `tests/test_development_checks.py` 用 `python3 -B -m unittest discover -s tests -p test_development_checks.py` 驗證盤點及樣本。另在總庫執行 `python3 -B -m unittest discover -s tests -p 'test_check_implementation.py'`。`tests/test_check_implementation.py` 會在隔離倉庫安裝、實際提交與解除掛鉤。

### 登記必備條件

[八項必備條件](development-checks.md#必備條件)登記在專案的 `$local_dir/baseline.json`，與 `checks.json` 放在一起，不進版控。`audit_checks.py` 會在 `requirements` 逐項列出狀態與原因。沒有登記的一律是缺口。

```json
{
  "types": {"jobs": ["Type check"]},
  "secrets": {"block": ["shots/after.png"], "allow": ["Assets/icon.png"]},
  "cases": {"manual": "CI 的 unit 工作。改壞折扣計算後失敗，還原後通過"},
  "imports": {"skip": "單一模組，沒有已決定的邊界"}
}
```

- `jobs` 引用 `checks.json` 的檢查名稱。先用 `probe_check.py --record` 跑過正反例，結果存入 `proofs.json`，盤點才會列為已達標。檢查設定或同目錄的輔助程式改動後，證明失效，須重跑。只改 `.md` 說明檔不影響。
- `secrets` 直接拿檔名試禁止清單。`block` 列建置、測試、驗收與登入流程真的會產生、但 `.gitignore` 沒有排除的檔名，從產生它的腳本找，不從已寫好的 `forbid` 反推。`allow` 列必須放行的素材。
- `manual` 用於 CI 或其他入口的檢查，寫明在哪裡執行、哪個錯例會失敗。工具無法核實，輸出會標為 `manual`。
- `skip` 寫不適用的理由。

盤點回傳 0 只表示讀取成功，有缺口也不會變成非零。登記格式錯誤回傳 2。工具無法判斷檢查範圍是否夠廣、錯例是否具代表性，也不會發現編譯器或相依版本改變，這些仍須審查。

### 先審查設定，再驗證攔截效果

用[共通審查標準](development-checks.md)選取高價值路徑。`audit_checks.py` 僅盤點索引檔名、部分建置標記、Hook 檔案及本機檢查設定，無 Git 時只看直屬檔案。`--path` 可重複指定新增或修改的相對路徑。它不執行專案命令，不展開動態相依。`matched_files` 是可能觸發檢查的檔案數，不能代表語意覆蓋率。`pre_commit_file` 比對目前直譯器和腳本路徑，外部管理器及其他 Git Hook 設定需另查。退出 0 只表示盤點成功。

```sh
python3 -I -B "$CAPA_ROOT/scripts/audit_checks.py" . --path src/store.py
```

`probe_check.py` 會執行指定的受信任命令。先核對執行檔、設定、輔助腳本及測試，不要將陌生專案或機密內容當樣本。可在啟用前以獨立目錄作為 `--local`，其中放 `checks.json` 和必要輔助程式。用合成的 `base/` 當原始檔案，`good/` 與 `bad/` 各自覆蓋同一組路徑。其他未改的必要輸入放在 `base/`。下例搭配上方的 Python syntax 設定，在新的空白樣本目錄重跑。

```sh
samples="$(mktemp -d)"
mkdir "$samples/base" "$samples/good" "$samples/bad"
printf 'n = 1\n' > "$samples/good/main.py"
printf 'n =\n' > "$samples/bad/main.py"
python3 -I -B "$CAPA_ROOT/scripts/probe_check.py" --local "$local_dir" \
  --job 'Python syntax' --samples "$samples" --expect SyntaxError --unrelated README.md
```

兩個樣本均須命中。合法版須通過且無指定診斷，錯例須失敗且出現具辨識力的錯誤訊息。預期診斷取自命令的標準輸出或錯誤輸出，避免僅比對檔名。只接受退出 1 作為違規，其他非零視為未完成，包含未驗證的 77。若原生工具使用不同退出碼，先確認語意再轉換。只對選定命令驗證，不會啟用 Hook。`--unrelated` 單獨驗證路徑選擇。刪除、改名、實際 Git 入口和舊違規移動另用隔離倉庫驗證。完成後可移除自己建立的樣本。
