# 自主執行與精修分工

## 執行原則

使用者只需描述作品與用途，不負責美術軟體操作。代理使用可用 CLI、API、MCP 或電腦操作完成修改、儲存及驗收。Blender 優先用工作副本的背景程序；確實需要 GUI 且可由代理控制時才使用。不能把使用者手動點選、刷權重、補畫或匯出列為必要步驟。

上游示例的固定面數、材質數值、色彩管理、工具名稱及作者測試結果不是本機已驗證事實。先查可用版本與能力，在目標副本測試；照需求適配參數。文件所說的「never both normal/displacement」等經驗值只適用其防止重複計算同一細節的上下文，不是所有資產的普遍限制。

缺少工具時回報實際缺項，完成可獨立執行的工作；不得假稱已精修或要求使用者自己做美術操作。平台權限拒絕不可藉換拼法重試繞過。外部服務生成／分析仍遵守既有預算，不由技能的迭代次數自行授權付費工作。

## 按階段載入

| 階段 | 技能與範圍 |
|---|---|
| 無參考的設計起點、2D 點陣生成／局部編修 | 可用的 imagegen；先建立並記錄設計基準 |
| 檢查作品、選擇最小有效修正 | [scenario-refine-loop](../../scenario-refine-loop/SKILL.md)，本機適配版可搭配 imagegen，不要求 Scenario 帳號 |
| 寫實宣傳圖片的光影、色彩與主體精修 | [photo-retouch-pro](../../photo-retouch-pro/SKILL.md)，不將攝影限制強加到卡通造型 |
| Blender 執行、工作副本、可視化檢查 | [scenario-blender-expert](../../scenario-blender-expert/SKILL.md) |
| 已有／生成模型的材質與貼圖 | [scenario-blender-texturing-shading](../../scenario-blender-texturing-shading/SKILL.md) |
| 動畫／遊戲用途的拓撲整理 | [scenario-blender-retopology](../../scenario-blender-retopology/SKILL.md) |
| UV 與貼圖烘焙 | [scenario-blender-uv-baking](../../scenario-blender-uv-baking/SKILL.md) |
| 燈光、渲染與合成 | [scenario-blender-lighting-rendering](../../scenario-blender-lighting-rendering/SKILL.md) |
| 幾何／UV 通過後，對照參考校準外觀 | [reference-look-calibration](../../reference-look-calibration/SKILL.md) |

2D 動畫依 animated-2d 流程選可操作的逐格、骨架或混合工具；3D 動畫仍需實際綁定與動畫能力。以上精修技能不自帶動畫工具，也不能把靜態圖晃動當成完整角色動畫。

## 校準腳本的界限

look_fit_report.py 需要 numpy 和 OpenCV。它使用亮度／飽和度閾值近似遮罩，並非語意分割；黑白、暗色、透明或背景複雜的圖可能不適用。它會將產品圖縮放至參考尺寸，先對齊相機及長寬比再比較，避免拉伸掩蓋造型差異。HSV 平均與色相差不能代表角色身份或美術品質；數值只輔助目視及多角度驗收。依賴缺失時可保留目視對照，不宣稱數值已測。
