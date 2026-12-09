---
name: reference-look-calibration
description: Calibrate Blender materials, lighting, camera crop, emission/glow, color management, and aura/HUD styling against supplied original/reference images using measurable color, brightness, saturation, bbox, and mask statistics. Use when a product must match the lighting/look of a source image or when audits say the product is too bright, desaturated, wrong hue, wrong glow, or wrong silhouette extent.
---

## 本機整合規則（2026-11-05）

先讀 [自主執行與精修分工](../art-production/references/companion-skills.md)。由代理完成操作與儲存；無參考時先建立設計基準；遵守 art-production 的階段外觀驗收及既有成本授權。下列上游流程如要求使用者操作軟體，改由代理使用可用工具執行，無法執行時如實回報。作者的測試結果不是本機驗證結果。



## MCP backend

Use when: Reference-based look-dev, lighting/material/color calibration, original-image visual matching, glow/aura/HUD matching, HSV/brightness/mask fit reports, final look pass after geometry and UV are locked.

For Blender execution, read [scenario-blender-expert](../scenario-blender-expert/SKILL.md). Use the available local CLI or connected bridge; this installation does not require the upstream text-to-blender plugin.
# Reference Look Calibration

This skill handles the final visual match after geometry and UVs are locked. It must not compensate for wrong shape, wrong UVs, or wrong camera framing.

## Inputs

- accepted geometry / UV fit reports;
- reference/original image(s);
- product preview render(s);
- optional mask overlays and multiview fit reports.

## Metrics

Use `scripts/look_fit_report.py` to compare:

- object/bright-mask IoU and bbox extent;
- configured hue-band mask IoU for glow/accent assets;
- mean/std HSV and BGR under object mask;
- brightness p95 / mean;
- saturation mean;
- hue drift.

## Calibration order

1. Camera crop / orthographic scale — object extent must match before color tuning.
2. World/background darkness.
3. Base material hue/value/saturation.
4. Emission strength and glow color.
5. Aura/HUD ring color and thickness.
6. Color management / exposure / gamma.
7. Final render overlay and metrics.

## Hard rules

- Do not tune lighting before geometry/UV fit gates pass.
- Do not change accent/glow hue away from the source reference unless the user explicitly asks.
- Do not hide mismatched geometry with bloom, fog, or overexposure.
- Write look metrics before and after calibration.

## Handoff

Consumes `validation/multiview_fit_report*.json` and product previews. Produces `validation/look_fit_report.json`, look overlays, and updated material/light/render settings.


來源：https://github.com/RobLe3/cc-blender-skill/tree/main/plugin/skills/reference-look-calibration 。2026-11-05 安裝前已適配本機自主操作規則；保留上游輔助檔案，未宣稱本機 Blender runtime 已通過驗證。
