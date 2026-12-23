# 本機提交前檢查

在信任的專案裡，用一個 Git `pre-commit` 執行快速檢查。先對照現有工具跑一個錯例和一個正常樣本，再決定要強制哪幾項。完整建置、跨服務測試及 E2E 留在功能接通後。這支工具不執行推送、不修改工作樹、不安裝其他 Hook。

**最小設定**

需要 Git、Python 3.10 以上及能執行 shell Hook 的環境。從目標專案根目錄執行，`CAPA_ROOT` 指向可信任的工具版本。設定與 Hook 由同一個本機倉庫的所有 worktree 共用。其他 clone、子模組和其他專案要各自決定是否啟用。

```sh
local_dir="$(git rev-parse --git-common-dir)/capa-checks"
mkdir -p "$local_dir"
```

在 `$local_dir/checks.json` 建立本機清單。若已有設定，保留原有內容並逐項確認。以下範例只需 Python 標準函式庫，會攔截指定檔名與暫存 Python 程式的語法錯誤。

```json
{
  "forbid": [".env", "*/.env"],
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
- 逐檔模式只讀新增、改名或修改後的檔案。`{file}` 是暫存版本的相對路徑。需要與既有問題比對時，`{old}` 提供原始內容的臨時路徑，`{previous}` 提供 Git 判定的舊檔名。新增檔案兩者皆為空字串。
- 群組模式列出 `inputs` 的相對檔名，任何一項有變動就執行一次，另可用 `paths` 加入觸發條件。只取出 `inputs`，應列齊會讀取的原始碼、測試和設定。刪除或改名導致必要輸入消失時要確認新的檢查範圍。兩種模式都只支援普通檔案，使用 Git 儲存的原始內容，沒有展開 LFS、子模組或連結。
- `command` 是參數陣列，`{python}` 沿用啟動直譯器，`{local}/` 可引用本機檢查目錄的自訂執行器。其餘替換符須各自佔一個參數。每次命令在獨立暫存目錄執行，限時 90 秒。不要把機密值寫進參數。命令與測試具有目前使用者的權限，僅在信任來源與暫存程式碼時啟用。
- 測試要列出 `cases` 與 `{report}`。工具會檢查新產生的 JUnit XML，每一組 `[classname, name]` 必須恰好通過一次。只靠命令退出碼無法識別漏跑。以下範例需要環境已安裝 pytest，實際名稱請以該執行器輸出為準。

```json
{
  "name": "Save",
  "inputs": ["store.py", "test_store.py"],
  "command": ["{python}", "-B", "-m", "pytest", "-q", "--junitxml", "{report}", "test_store.py"],
  "cases": [["test_store", "test_failed_save_preserves_value"]]
}
```

退出碼 0 表示命中項目已過或沒有對應命令，輸出會區分兩者。1 代表違規或命令失敗，2 代表缺件、證據不足或執行異常。後兩者都會中止此次提交。使用者可以略過本機掛鉤，未選到的路徑、測試斷言是否有效、整個產品是否可交付仍須另行判斷。候選提交的功能地圖核對見[交付檢查](feature-check.md)。

## staged-checks

- 目標 在本機提交前攔下已設定的錯誤，保留未暫存部分。
- 前置 已核對命令、檔案觸發範圍與必跑案例。Git 使用本次提交的索引。
- 操作 先暫存錯誤版本，在工作目錄修正但不重新暫存，執行檢查。再反向操作。
- 路徑 `scripts/check_implementation.py` 的 verify 依 HEAD 和暫存樹選取命令，`scripts/check_test_cases.py` 的 check 核對本輪必要案例。
- 成功 只依本次準備提交的版本判定。未暫存修改保留在原處。
- 失敗 命令失敗、必要案例缺失或重複、執行中版本改變時阻止提交。
- 驗證 在總庫執行 `python3 -B -m unittest discover -s tests -p 'test_check_implementation.py'`。`tests/test_check_implementation.py` 會在隔離倉庫安裝、實際提交與解除掛鉤。
