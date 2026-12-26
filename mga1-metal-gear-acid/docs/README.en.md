# MGA1 Technical Documentation Index

[简体中文](README.md) | **English**

This directory contains 10 sanitized Chinese technical documents for PSP **Metal Gear AC!D** (`ULJM-05001` v1.02). References to excluded local directories (`work/`, `output/`, `reports/`, `translations/`) appear as inline code.

| Document | Summary |
| --- | --- |
| [Container Packing & ISO Layout (Chinese)](资源封包.md) | 43 ZAR / 85 DAR structure, alignment rules, roundtrip & resize guards |
| [Text Codec & Token Contract (Chinese)](文本编码.md) | `BOOT.BIN` evidence, `0x6000` style mask, glyph addressing & `<R=...>` protection |
| [Font Scheme (Chinese)](字体方案.md) | Single-source 24×24 Noto Sans SC / 10×10 Fusion10 settings & sample readback |
| [Full-Game Font Strategy (Chinese)](全量字体策略.md) | Capacity budgets, 2-bank 2,040-slot runtime probe & conditional reallocation |
| [ISO EOF Append Layout (Chinese)](ISO追加布局.md) | Explicit EOF-append relocation for grown ZARs, LE/BE extent & PVD updates |
| [Full Build Guide (Chinese)](全量构建.md) | `acd1_build_full.py` input contracts, same-Unicode reuse audit & CLI usage |
| [Full Text & Glyph Preparation (Chinese)](全量文本与字形准备.md) | 60,420-slot ledger preparation and 1,448 original glyph mapping pipeline |
| [Translation Format & Rules (Chinese)](翻译格式与规则.md) | Placeholder format, raw preserved spans, terminology & byte budget contracts |
| [Release Notes v006 (Chinese)](交付说明-v006.md) | Full-text `v006` scope, SHA-256, offline checks & untested runtime notice |
| [Release Notes v007 (Chinese)](交付说明-v007.md) | Title credit `v007` scope, `title_bg.txp` edit details & readback status |
