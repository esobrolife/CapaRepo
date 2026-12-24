# 專案掛載與同步

使用者可在掛載管理面板的「AI 自動讀取 CapaRepo 規則」中，為各工具及各自的設定目錄獨立啟用或停用自動讀取。偵測到新目錄只列出入口，須經使用者選擇才寫入。停用只移除讀取指令，保留規則檔、Skills 和既有專案掛載。僅在本機使用者指令檔中保留總庫位置與讀取指令。專案設定、私人規則、憑證及技能內容不寫入全域檔。未掛載的新專案也可讀通用規則，只有已掛載的專案才套用該專案選取的補充規則。這不授權自動掛載、擴權或改寫專案檔案。

## 專案層級掛載與 Git 清潔原則（方案 B）

- 不將專案相關規則寫入全域設定檔，避免不同性質的專案互相干擾。
- 使用 `scripts/setup_links.py`（或雙擊 `開啟專案掛載管理.command` / `.bat`）依 **`bundles.json` 定義的 Bundles（多選套件）** 將規則與 Skills 掛載進目標專案：
  - **`default`（預設必含）**：掛載通用規則 `base.md`、`coding-standards.md`、可用的 `.capa/.local.env` 與 `default` bundle 的通用 Skills。
  - **領域／自訂 Bundles（按需多選）**：例如 `company`（額外掛載 `company.md`，並放 `.capa/external-tracking` 標記，讓進度追蹤工具不另建計畫）、`marketing`、`blender`、`photo` 或個人自訂 Bundle；腳本會從平放總庫（`KnowRepo/private-skills/` → `CapaRepo/skills/` → `CapaRepo/.local-skills/`）依名稱掛載個別 Skill，避免載入無關領域 Skill 浪費 Token 或誤觸發：
    - **Codex / Claude Code / Gemini CLI**：維持軟連結（symlink）至 `.agents/skills/`、`.claude/skills/`、`.gemini/skills/`。
    - **Antigravity (`agy`)**：因 `agy` 掃描專案時會基於安全邊界略過指向專案外的 symlink，額外於 `.agent/skills/` 建立受 `.capa-managed` 標記管理的跨平台實體同步副本（macOS 優先 APFS CoW Clone、Linux 優先 Reflink、Windows／跨磁碟自動實體複製，並以指紋差量同步）。
- 所有掛載與同步至專案的路徑一律寫入該專案的 **`.git/info/exclude`**，**禁止修改目標專案原本的 `.gitignore`**，確保專案 `git status` 乾淨。
- 若目標專案已存在 `AGENTS.md` 或 `CLAUDE.md`，**絕不覆蓋原檔**。

更新掛載不會啟用提交前檢查。變更前核對既有 manifest、使用者自建目錄及未保存修改，避免順帶更動無關項目。
