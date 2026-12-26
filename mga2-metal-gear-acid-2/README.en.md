# PSP Metal Gear AC!D 2 (MGA2) Final Toolchain

[简体中文](README.md) | **English**

This directory contains the **20 final tool scripts**, **6 offline unit test suites**, and **9 sanitized Chinese technical documents** for the Japanese PSP release of **Metal Gear AC!D 2** (`ULJM-05047` / `DISC_VERSION 1.05`, final chain `v012` → `v013` → `v014`).

> [!IMPORTANT]
> **Verification Status (Strict)**:
> `v014` passed **independent 462-file ISO readback, 9,421 tracked-slot checks, and 38 texture-copy pixel audits**, and was confirmed "tested OK" by the user as the accepted baseline. No claim is made of full branching playthrough or real PSP hardware verification.

## Key Parameters & Final Progression

- **Base Disc**: `ULJM-05047` v1.05 (917,667,840 bytes), SHA-256 `67311c4026d987ebfbbaabd79145cbb767a8cd4c5594f5219583433ec8e36eab`
- **Containers & Scripts**: 71 ZAR / 142 DAR (3,051 members) / 72 GCX+FCX (15,044 raw slots, 9,421 tracked)
- **Codec**: Clears `0x4000` style bit; regular 18×18 GCX supports 3-bank 3,060 slots; `init/res_rsrc.fcx` wraps past 1,020 in practice
- **`v012` FCX Wraparound Fix**: Scans all 2,200 FCX slots, relocates 114 out-of-bank glyphs into unused bank-0 slots (1,151→1,020), and enforces a hard 1,020 cap
- **`v013` Unified Unifont 18**: Unifies 70 GCX files / 7,421 translated slots (body + ruby) onto native 16×16 GNU Unifont 18.0.01 (1px padding in 18×18, zero scaling)
- **`v014` Fixed-Slot TXP Edits**: Renders `metalmouse汉化` on `lay_title_0.txp` texture #1 and replaces the 3 Japanese alpha-mask lines on `tobidacid_tex.txp` texture #1 with zero size/offset changes
- **Zero-LBA-Move Fitting**: Uses `zlib level 9` + optional `Zopfli` to fit all 70 target ZARs inside original ISO zero gaps

## 20 Final Tool Scripts

| Script | Responsibility |
| --- | --- |
| `tools/iso_project.py` | Read-only inventory and extraction for `ULJM-05047` |
| `tools/archives.py` | ZAR / DAR parsing, roundtrip, and bounded top-level GCX/FCX resize |
| `tools/gcx_resources.py` | GCX / FCX resource table parser and fixed-length patcher |
| `tools/text_codec.py` | MGA2 token codec (`0x4000` style mask, control tags, bank 2/4/6 encoding) |
| `tools/export_gcx_tree.py` | Exports all 15,044 raw slots from 72 GCX/FCX scripts |
| `tools/font_probe.py` | 18×18 / 10×10 2bpp cell codec & strict append (enforces ≤1,020 for FCX) |
| `tools/build_iso.py` | Fixed-LBA ISO9660 builder with full `pycdlib` readback |
| `tools/fit_sample.py` | `zlib 9` + optional `Zopfli` zero-gap compression fitter |
| `tools/make_sample.py` | Shared JSON writer, text encoding, and tag-order check helpers |
| `tools/fcx_font_fix.py` | `v012` FCX wraparound compaction allocator |
| `tools/build_fontfix_v012.py` | `v012` build entry point |
| `tools/audit_fontfix_v012.py` | `v012` independent addressing & 12,096 glyph-byte audit |
| `tools/unified_font_v013.py` | `v013` GNU Unifont 18.0.01 native 16×16 loader & packer (`MGA2_FONT_UNIFONT`) |
| `tools/build_fontstyle_v013.py` | `v013` 70-GCX unified font builder |
| `tools/audit_fontstyle_v013.py` | `v013` independent audit of 15,044 slots & 108,328 glyph bytes |
| `tools/mga2_textures.py` | QAR / TXP parser, PSP swizzle/unswizzle & RGBA decoder |
| `tools/export_all_texture_png.py` | Batch exporter for TXP textures to PNG for review |
| `tools/title_assets_v014.py` | `v014` fixed-slot `lay_title_0.txp` credit & `tobidacid_tex.txp` alpha-mask patcher |
| `tools/build_title_v014.py` | `v014` build entry point |
| `tools/audit_title_v014.py` | `v014` independent audit of 38 texture copies & text preservation |

## 6 Offline Unit Test Suites (`tests/`)

| Test File | Coverage |
| --- | --- |
| `tests/test_gcx_resources.py` | Tail-slot bounds, mismatched slot sizes, and alias conflicts |
| `tests/test_text_codec.py` | Real card names, low-byte control values, style bits, multi-page codes, missing glyphs |
| `tests/test_resource_tail.py` | Opaque resource-tail preservation |
| `tests/test_opaque_symbol.py` | Special symbol preservation and tag-order checks |
| `tests/test_fcx_font_fix.py` | `v012` FCX free-slot reuse, alias sync, and 1,020-cap guard |
| `tests/test_unified_font_v013.py` | `v013` Unifont character selection & consumer guards (skips 4 glyph tests when hex file is absent) |

```powershell
python -B -m unittest discover -s tests -v
```

## Technical Docs Index

See [docs/README.en.md](docs/README.en.md) for the English index of the 9 sanitized Chinese technical documents.
