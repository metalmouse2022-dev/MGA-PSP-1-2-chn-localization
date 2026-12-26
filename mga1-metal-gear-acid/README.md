# PSP《合金装备 AC!D》（MGA1）终版工具链

**简体中文** | [English](README.en.md)

本目录保存 PSP 日版《**合金装备 AC!D**》（`ULJM-05001` / `DISC_VERSION 1.02`）简体中文化工程终版（`v006` 全量文本 / `v007` 标题署名）的 **18 个工具脚本**与 **10 篇中文核心技术文档**。

> [!IMPORTANT]
> **验证状态声明（严格区分）**：
> `v006` 与 `v007` 均已通过构建完整性检查与 **283 个 ISO 文件的独立回读校验**；按用户明确要求，**未启动模拟器或实机运行验证 `v006` / `v007`**。早期小样 `v005` 及 2,040 字形边界探针曾通过运行检查。

## 关键参数速览

- **底本哈希**：`ULJM-05001` v1.02（183,728,128 字节），SHA-256 `f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475`
- **容器与双表**：43 ZAR / 85 DAR / 43 对 `scenerio.gcx` + `localfont.fcx`（`suspsave` 为零槽特例，42 对正常字库）
- **文本覆盖（`v006`）**：60,420 来源槽 → 4,428 待译单元 / 44,931 处引用（178 单元原英文/图形/控制保留）
- **编码特征**：规范化清除 `0x6000` 双样式位；`bank2 + bank4` 0..2039 共 2,040 槽
- **单一字源**：大字 Noto Sans SC（`22px / w500`、原点 `(1, -2)`、24×24/2bpp）；小字 Fusion Pixel 10px（10×10/2bpp）；无逐字 fallback
- **ISO 布局与署名（`v007`）**：显式 EOF 追加布局（更新双端 extent/length 与 PVD）；`title_bg.txp` 第 10 张纹理右侧画布由 288 扩展至 480px，使用 Fusion10 绘制 `metalmouse汉化`

## 18 个终版工具脚本职责

| 脚本 | 职责 |
| --- | --- |
| `tools/acd1_inventory.py` | 只读盘点 `ULJM-05001` 底本并生成文件/资源清单 |
| `tools/acd1_archives.py` | ZAR / DAR 解析、原样回环及顶层 GCX/FCX 有界重排 |
| `tools/acd1_gcx_resources.py` | GCX / FCX 资源表解析与等长槽修改 |
| `tools/acd1_codec.py` | 一代 token 编解码（`0x6000` 样式位掩码、控制标签与 `<R=...>` 保护） |
| `tools/acd1_text_probe.py` | 全量 86 脚本 token 扫描与原字形哈希映射验证 |
| `tools/acd1_fonts.py` | 24×24 / 10×10 2bpp 字格解析与单字源光栅化（支持 `MGA1_FONT_*` 环境变量） |
| `tools/acd1_font_budget.py` | 保守/条件重排字库预算规划与 `0..2039` 双 bank 编码 |
| `tools/acd1_full_font.py` | 全量同 Unicode 原格复用与点阵逐格审计 |
| `tools/acd1_original_map_policy.py` | 原字形可读映射校验策略 |
| `tools/acd1_finalize_original_map.py` | 汇总并校验 1,448 个原 24px 字形可读映射 |
| `tools/acd1_prepare_translation.py` | 从 60,420 来源槽生成去重译文账本与保护掩码 |
| `tools/acd1_translation_contract.py` | 译稿占位符、原 raw 保护块、假名残留与字节预算合同校验 |
| `tools/acd1_candidate_budget.py` | 候选字集与场景物理容量预算分析 |
| `tools/acd1_build_iso.py` | 固定 LBA ISO9660 构建器与全盘 `pycdlib` 回读校验 |
| `tools/acd1_build_iso_relocated.py` | 显式 ZAR EOF 追加布局构建器（双端 extent/length 与 PVD 更新） |
| `tools/acd1_build_full.py` | `v006` 全量文本装配入口（GCX/FCX 双表同步 + 容器重封 + ISO 回读） |
| `tools/acd1_media_images.py` | QAR / TXP 贴图解包与像素反交错（unswizzle） |
| `tools/acd1_add_title_credit.py` | `v007` 开始画面 `title_bg.txp` 画布扩展与 Fusion10 署名写入 |

> 注：未上传依赖私有凭据/API 的批处理脚本与大文本审校脚本；完整重建 `v006`/`v007` 需自备原版 ISO、开源字体与本地译文账本。

## 技术文档入口

请参阅 [docs/README.md](docs/README.md)（共 10 篇脱敏中文文档）。
