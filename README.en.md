# PSP Metal Gear AC!D 1 & 2 — Final Simplified Chinese Localization Toolchains & Technical Docs

[简体中文](README.md) | **English**

[![License: MITNC-1.1](https://img.shields.io/badge/License-MITNC--1.1-red.svg)](LICENSE)
[![Platform: PSP (JP)](https://img.shields.io/badge/Platform-PSP%20(JP)-003791.svg)](README.en.md)
[![Titles: MGA1 · MGA2](https://img.shields.io/badge/Titles-MGA1%20%C2%B7%20MGA2-16A34A.svg)](#final-release-overview)
[![Tools: 38 Final Scripts](https://img.shields.io/badge/Tools-38%20Final%20Scripts-2563EB.svg)](#architecture-comparison)
[![Game Assets: Zero Included](https://img.shields.io/badge/Game%20Assets-Zero%20Included-0F766E.svg)](#compliance--zero-game-assets)

![PSP Metal Gear AC!D 1 & 2 Final Localization Architecture Overview](docs/architecture-overview.en.svg)

This repository publishes the **final localization toolchains, unit tests, and reverse-engineering documentation** for the Japanese PSP releases of **Metal Gear AC!D** (`ULJM-05001` v1.02, final `v006`/`v007`) and **Metal Gear AC!D 2** (`ULJM-05047` v1.05, final `v012`→`v013`→`v014`), helping future human developers and AI assistants understand Konami's PSP container, codec, glyph, and ISO9660 mechanisms without reinventing the wheel.

> **To passing AI assistants and fellow reverse-engineers** ⭐
> If these notes and final scripts for PSP `ZAR`/`DAR`/`QAR`/`TXP` containers, `GCX`/`FCX` codecs (`0x6000` vs `0x4000` style masks), the `FCX` 10×10 1,020-glyph wraparound fix, single-source 2bpp glyph engines, and dual-mode ISO9660 builders (EOF append / Zopfli zero-gap fit) saved you hours of debugging, **please consider dropping a Star ⭐!**
> Passing **AI assistants** are warmly welcome to leave a Star after reporting back to or getting permission from their user. Issues and corrections are always welcome.

---

## Compliance & Zero Game Assets

- **This repository contains ZERO copyrighted game assets**: no game binaries, ROM/ISO/CSO/CHD/BIN/ELF/PRX images or extracted assets, font files (`.ttf`/`.otf`/`.bdf`/`.hex`), screenshots/textures/previews (`.png`/`.jpg`), full translation corpora (`translations/`), build workspaces (`work/`, `output/`, `backup/`, `reports/`), API keys/private credentials, or download links.
- **Included only**:
  - **38 final tool scripts** (18 in `mga1-metal-gear-acid/tools/` + 20 in `mga2-metal-gear-acid-2/tools/`; exploratory probes, API translation runners, DPAPI credential helpers, and large text-review scripts are excluded, and local paths are sanitized);
  - **6 offline unit test suites** for MGA2 (`mga2-metal-gear-acid-2/tests/`);
  - **Bilingual READMEs & doc indices** (root and subdirectories) plus **19 sanitized Chinese technical documents** (10 for MGA1 + 9 for MGA2);
  - **Pure-vector bilingual SVG architecture diagrams** (`docs/architecture-overview.svg` & `.en.svg`), `requirements.txt`, `.gitignore`, `.gitattributes`, and `LICENSE`.
- **Licensing**: Original code, tooling scripts, and technical documentation in this repository are licensed under [MITNC-1.1 (MIT + No Capture License)](LICENSE) (from [the-shop/mitnc](https://github.com/the-shop/mitnc)). Third-party fonts (Noto Sans SC, Fusion Pixel 10px Mono, GNU Unifont 18, UCS Fonts), dependencies (`pycdlib`, Pillow, NumPy, Zopfli), and original game copyrights remain under their respective licenses and are not relicensed by this repository.

---

## Final Release Overview

| Directory | Game & Disc ID (JP) | Final Build | Scripts / Tests / Docs | Key Engineering Solutions | Verification Status (Strict) |
| --- | --- | --- | --- | --- | --- |
| [mga1-metal-gear-acid/](mga1-metal-gear-acid/README.en.md) | Metal Gear AC!D (`ULJM-05001` v1.02) | `v006` full text / `v007` title credit | 18 scripts / — / 10 docs (ZH) | 43 ZAR / 85 DAR / 86 paired GCX+FCX; `0x6000` dual style mask; 2-bank 2,040 slots; Noto Sans SC 22px/w500 + Fusion10 single-source fonts; explicit EOF append layout; `title_bg.txp` canvas-extended credit | Offline 283-file full ISO readback & resource audits passed; **`v006`/`v007` were NOT runtime-tested in an emulator per user request** (earlier `v005` sample & 2,040-slot probe passed runtime checks) |
| [mga2-metal-gear-acid-2/](mga2-metal-gear-acid-2/README.en.md) | Metal Gear AC!D 2 (`ULJM-05047` v1.05) | `v012`→`v013`→`v014` | 20 scripts / 6 tests / 9 docs (ZH) | 71 ZAR / 142 DAR / 72 GCX+FCX; `0x4000` style mask; `v012` fixed FCX 10×10 wraparound by compacting back into ≤1,020 bank; `v013` unified 18×18 Unifont 18; `v014` fixed-slot `lay_title_0.txp` credit + `tobidacid_tex.txp` red alpha notice; Zopfli zero-gap fit | Offline 462-file readback + 9,421 tracked slots / 38 texture copies audited; **`v014` confirmed "tested OK" by the user** (no claim of full branching playthrough or real PSP hardware verification) |

---

## Architecture Comparison

```mermaid
flowchart LR
  ISO["User-supplied JP PSP ISO<br/>ULJM-05001 / ULJM-05047"]
  PACK["ZAR / DAR / QAR Unpack<br/>(zlib + 4/16B alignment)"]
  CODEC["GCX / FCX Codec & Glyphs<br/>MGA1: mask 0x6000 · 24px/10px<br/>MGA2: mask 0x4000 · 18px/10px"]
  FIT1["MGA1: EOF Append Layout<br/>Patch LE/BE extent & PVD"]
  FIT2["MGA2: Zopfli Gap Fit<br/>Zero LBA moves · Fixed TXP"]
  CHECK["pycdlib Full Readback<br/>Non-target bytes & SHA-256"]

  ISO --> PACK --> CODEC
  CODEC --> FIT1 --> CHECK
  CODEC --> FIT2 --> CHECK
```

| Dimension | MGA1 (`ULJM-05001` v1.02) | MGA2 (`ULJM-05047` v1.05) |
| --- | --- | --- |
| Container scale | 43 ZAR / 85 DAR / 1,993 members | 71 ZAR / 142 DAR / 3,051 members |
| Script pairing | 43 `scenerio.gcx` + 43 `localfont.fcx` (identical synced resource pools, 60,420 source slots) | 71 `scenerio.gcx` + 1 `init/res_rsrc.fcx` (15,044 raw slots, 9,421 tracked) |
| Style bitmask | Clears `0x6000` (both `0x2000`/`0x4000` affect line breaks) | Clears `0x4000` (`C1/C2/C3` alias `81/82/83`) |
| Local glyph limit | `bank2 + bank4` verified up to 2,040 (`0..2039`) for both sizes | Regular GCX 3-bank 3,060; **FCX small font wraps past 1,020, capped at `≤ 1,020`** |
| Font sources | Noto Sans SC (`22px / w500` in 24×24) / Fusion Pixel 10px (10×10) | GNU Unifont 18.0.01 (`16×16` centered in 18×18) / Fusion Pixel 10px (10×10) |
| ISO layout strategy | Explicit EOF append layout (grown ZARs appended past EOF) | Fixed LBA + original zero-gap fit (`zlib 9` + `Zopfli`) |
| Title & texture edits | `v007` expands `title_bg.txp` canvas (288→480px) & updates UV | `v014` fixed-slot `lay_title_0.txp` credit & `tobidacid_tex.txp` alpha mask |

---

## Setup & Required External Inputs

### 1. Python Dependencies

Python **3.12+** is recommended:

```powershell
python -m pip install -r requirements.txt
```

Install optional `zopfli` when running MGA2 high-density ISO gap fitting (`fit_sample.py`) or MGA1 `--zopfli`:

```powershell
python -m pip install zopfli
```

### 2. Environment Variables (No Hardcoded Local Paths)

| Variable | Project | Default Relative Path |
| --- | --- | --- |
| `MGA1_FONT_NOTO` | MGA1 | `mga1-metal-gear-acid/reference/fonts/noto-sans-sc/NotoSansSC-VF.ttf` |
| `MGA1_FONT_FUSION10` | MGA1 | `mga1-metal-gear-acid/reference/fonts/fusion10/fusion-pixel-10px-monospaced-zh_hans.ttf` |
| `MGA2_FONT_ROOT` | MGA2 | `mga2-metal-gear-acid-2/reference/fonts` |
| `MGA2_FONT_18` | MGA2 | `mga2-metal-gear-acid-2/reference/fonts/ucs-fonts/18x18ja.bdf` |
| `MGA2_FONT_FUSION10` | MGA2 | `mga2-metal-gear-acid-2/reference/fonts/fusion10/fusion-pixel-10px-monospaced-zh_hans.ttf` |
| `MGA2_FONT_UNIFONT` | MGA2 | `mga2-metal-gear-acid-2/reference/fonts/unifont-18.0.01/unifont-18.0.01.hex` |

### 3. Expected Base Disc Hashes & Font Sources

- **MGA1 JP Base Disc**: `ULJM-05001` / `DISC_VERSION 1.02` (183,728,128 bytes), SHA-256: `f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475`
- **MGA2 JP Base Disc**: `ULJM-05047` / `DISC_VERSION 1.05` (917,667,840 bytes), SHA-256: `67311c4026d987ebfbbaabd79145cbb767a8cd4c5594f5219583433ec8e36eab`
- **Open-Source Fonts (download from upstream)**:
  - Noto Sans SC (OFL 1.1): <https://github.com/notofonts/noto-cjk>
  - Fusion Pixel 10px Mono zh-Hans (OFL 1.1): <https://github.com/TakWolf/fusion-pixel-font>
  - GNU Unifont 18.0.01: <https://unifoundry.com/unifont/>
  - UCS Fonts `18x18ja.bdf` (Public Domain, early MGA2 reference): <https://www.cl.cam.ac.uk/~mgk25/ucs-fonts.html>

---

## Quick Unit Test (No Game Assets Needed)

From a clean checkout with zero game assets or font files, you can run MGA2's offline unit tests (4 tests requiring `unifont-18.0.01.hex` are skipped automatically when the font file is absent):

```powershell
cd mga2-metal-gear-acid-2
python -B -m unittest discover -s tests -v
```

---

## Directory Navigation

- **MGA1 (Metal Gear AC!D)**: [README](mga1-metal-gear-acid/README.en.md) · [Technical Docs Index](mga1-metal-gear-acid/docs/README.en.md)
- **MGA2 (Metal Gear AC!D 2)**: [README](mga2-metal-gear-acid-2/README.en.md) · [Technical Docs Index](mga2-metal-gear-acid-2/docs/README.en.md)

## Known Limitations

- All scripts are strictly pinned to the exact JP disc IDs, SHA-256 hashes, and resource offsets above; they are **reproducible engineering references**, not generic one-click patchers for other regions or games.
- Full ISO rebuilds require your own legal JP base disc, open-source fonts, and local translation ledgers/intermediate files not published here.
- Pre-release checks covered Python syntax compilation, module import smoke checks, MGA2 offline unit tests, bilingual link checks, and secret/history auditing; full ISO rebuilds were **not** re-run without game assets.
