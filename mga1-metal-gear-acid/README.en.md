# PSP Metal Gear AC!D (MGA1) Final Toolchain

[简体中文](README.md) | **English**

This directory contains the **18 final tool scripts** and **10 sanitized Chinese technical documents** for the Japanese PSP release of **Metal Gear AC!D** (`ULJM-05001` / `DISC_VERSION 1.02`, final builds `v006` full text and `v007` title credit).

> [!IMPORTANT]
> **Verification Status (Strict)**:
> Both `v006` and `v007` passed build integrity checks and **independent full 283-file ISO readback**. Per explicit user instruction, **neither `v006` nor `v007` was runtime-tested in an emulator or on real hardware**. Earlier sample `v005` and the 2,040-slot font boundary probe did pass runtime checks.

## Key Parameters

- **Base Disc**: `ULJM-05001` v1.02 (183,728,128 bytes), SHA-256 `f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475`
- **Containers & Paired Scripts**: 43 ZAR / 85 DAR / 43 pairs of `scenerio.gcx` + `localfont.fcx` (`suspsave` is a zero-slot special case; 42 normal font pairs)
- **Text Coverage (`v006`)**: 60,420 source slots → 4,428 units / 44,931 references (178 English/graphic/control units preserved verbatim)
- **Codec**: Clears `0x6000` dual style bits; `bank2 + bank4` covers `0..2039` (2,040 slots)
- **Single-Source Fonts**: Noto Sans SC (`22px / w500`, origin `(1, -2)`, 24×24 2bpp) + Fusion Pixel 10px (10×10 2bpp); zero per-character fallback
- **ISO Layout & Credit (`v007`)**: Explicit EOF append layout (updates LE/BE extent, length, and PVD); expands `title_bg.txp` texture #10 canvas from 288 to 480 px and renders `metalmouse汉化` in Fusion10

## 18 Final Tool Scripts

| Script | Responsibility |
| --- | --- |
| `tools/acd1_inventory.py` | Read-only inventory of `ULJM-05001` ISO and resource manifests |
| `tools/acd1_archives.py` | ZAR / DAR parsing, byte-exact roundtrip, and bounded top-level GCX/FCX resize |
| `tools/acd1_gcx_resources.py` | GCX / FCX resource table reader and fixed-length slot patcher |
| `tools/acd1_codec.py` | MGA1 token codec (`0x6000` style mask, control tags, and `<R=...>` protection) |
| `tools/acd1_text_probe.py` | Full 86-script token scanner and original glyph hash mapping |
| `tools/acd1_fonts.py` | 24×24 / 10×10 2bpp cell codec & single-source rasterizer (`MGA1_FONT_*` env vars) |
| `tools/acd1_font_budget.py` | Conservative/conditional font budget planner and `0..2039` 2-bank encoder |
| `tools/acd1_full_font.py` | Same-Unicode original cell reuse & per-cell bitmap auditing |
| `tools/acd1_original_map_policy.py` | Policy checks for readable original glyph maps |
| `tools/acd1_finalize_original_map.py` | Aggregates and verifies the 1,448 original 24px glyph map |
| `tools/acd1_prepare_translation.py` | Builds deduplicated translation ledger and protection masks from 60,420 slots |
| `tools/acd1_translation_contract.py` | Validates placeholders, raw preserved blocks, residual kana, and byte budgets |
| `tools/acd1_candidate_budget.py` | Memory budget checker for candidate glyph sets and ZAR capacities |
| `tools/acd1_build_iso.py` | Fixed-LBA ISO9660 builder with full `pycdlib` readback |
| `tools/acd1_build_iso_relocated.py` | Explicit EOF-append ISO9660 builder (updates LE/BE extent/length and PVD) |
| `tools/acd1_build_full.py` | `v006` full-text assembler (paired GCX/FCX sync + repack + ISO readback) |
| `tools/acd1_media_images.py` | QAR / TXP texture parser and PSP pixel unswizzle helpers |
| `tools/acd1_add_title_credit.py` | `v007` title credit patcher (expands `title_bg.txp` canvas + Fusion10 text) |

> Note: API batch runners, DPAPI credential helpers, and large text-review scripts are excluded. Full rebuilds require your own legal base ISO, fonts, and local translation ledger.

## Technical Docs Index

See [docs/README.en.md](docs/README.en.md) for the English index of the 10 sanitized Chinese technical documents.
