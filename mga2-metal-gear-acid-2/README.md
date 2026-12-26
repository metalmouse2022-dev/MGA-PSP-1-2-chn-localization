# PSP《合金装备 AC!D 2》（MGA2）终版工具链

**简体中文** | [English](README.en.md)

本目录保存 PSP 日版《**合金装备 AC!D 2**》（`ULJM-05047` / `DISC_VERSION 1.05`）简体中文化工程终版链路（`v012` 小字修复 → `v013` 大字统一 → `v014` 标题署名与提示图）的 **20 个终版工具脚本**、**6 组离线单元测试**与 **9 篇中文核心技术文档**。

> [!IMPORTANT]
> **验证状态声明（严格区分）**：
> `v014` 已通过 **462 个 ISO 文件独立回读、9,421 个跟踪槽与 38 个纹理副本像素审计**，并获用户确认“测试无误”设为已验收回退基线；未声称覆盖全剧情分支或原 PSP 实机通关。

## 关键参数与终版演进

- **底本哈希**：`ULJM-05047` v1.05（917,667,840 字节），SHA-256 `67311c4026d987ebfbbaabd79145cbb767a8cd4c5594f5219583433ec8e36eab`
- **容器与脚本**：71 ZAR / 142 DAR（3,051 成员）/ 72 GCX+FCX（15,044 原始槽，9,421 跟踪槽）
- **编码特征**：清除 `0x4000` 样式位；普通 18×18 GCX 支持 3-bank 3,060 格；`init/res_rsrc.fcx` 实测超 1,020 折回首段
- **`v012` 小字跨段修复**：批量扫描 2,200 个 FCX 槽，将 114 个越界字形迁入首段空位（1,151→1,020 格），小字追加器新增 1,020 硬上限防回归
- **`v013` 大字统一 Unifont 18**：将 70 个 GCX、7,421 个已译槽正文与注音统一为原生 16×16 GNU Unifont 18.0.01（四周留 1px 居中入 18×18，零缩放）
- **`v014` 固定槽位贴图**：`lay_title_0.txp` 第 1 纹理写入 `metalmouse汉化`；`tobidacid_tex.txp` 第 1 纹理仅替换三段日文红色透明提示文字，原槽位与尺寸零搬迁
- **零 LBA 搬迁拟合**：通过 `zlib level 9` + 可选 `Zopfli` 将 70 个目标 ZAR 全部塞入原 ISO 全零连续间隙

## 20 个终版工具脚本职责

| 脚本 | 职责 |
| --- | --- |
| `tools/iso_project.py` | 只读盘点 `ULJM-05047` 底本与提取分析输入 |
| `tools/archives.py` | ZAR / DAR 解析、回环及顶层 GCX/FCX 有界重排 |
| `tools/gcx_resources.py` | GCX / FCX 资源表解析与等长槽修改 |
| `tools/text_codec.py` | 二代 token 编解码（`0x4000` 样式位、控制码、bank 2/4/6 地址） |
| `tools/export_gcx_tree.py` | 导出 72 个 GCX/FCX 全部 15,044 个原始槽 |
| `tools/font_probe.py` | 18×18 / 10×10 2bpp 字格解析与严格追加（FCX 强制 ≤1,020 上限） |
| `tools/build_iso.py` | 固定 LBA ISO9660 构建器与全盘 `pycdlib` 回读校验 |
| `tools/fit_sample.py` | `zlib 9` + 可选 `Zopfli` 零间隙压缩拟合器 |
| `tools/make_sample.py` | 公共 JSON 保存、文本编码与标签顺序校验工具 |
| `tools/fcx_font_fix.py` | `v012` FCX 小字跨段回绕压缩重分配核心算法 |
| `tools/build_fontfix_v012.py` | `v012` 小字修复构建入口 |
| `tools/audit_fontfix_v012.py` | `v012` 独立寻址与 12,096 处字形字节审计 |
| `tools/unified_font_v013.py` | `v013` GNU Unifont 18.0.01 原生 16×16 读取与居中打包（支持 `MGA2_FONT_UNIFONT`） |
| `tools/build_fontstyle_v013.py` | `v013` 70 个 GCX 统一字形重建入口 |
| `tools/audit_fontstyle_v013.py` | `v013` 全量 15,044 槽与 108,328 次字形字节独立审计 |
| `tools/mga2_textures.py` | QAR / TXP 贴图解析、PSP 交错/反交错与 RGBA 解码 |
| `tools/export_all_texture_png.py` | 批量导出全游戏 TXP 贴图为 PNG 供筛选 |
| `tools/title_assets_v014.py` | `v014` 固定槽位 `lay_title_0.txp` 署名与 `tobidacid_tex.txp` alpha 提示合成 |
| `tools/build_title_v014.py` | `v014` 标题与提示图构建入口 |
| `tools/audit_title_v014.py` | `v014` 38 个纹理副本及全盘文本保持独立审计 |

## 6 组离线单元测试（`tests/`）

| 测试文件 | 覆盖内容 |
| --- | --- |
| `tests/test_gcx_resources.py` | 末资源边界、错误槽位与别名冲突保护 |
| `tests/test_text_codec.py` | 真实卡名、低字节控制值、样式位、跨页字码与缺字拒绝 |
| `tests/test_resource_tail.py` | 资源槽不透明尾部字节保护 |
| `tests/test_opaque_symbol.py` | 特殊符号原样保留与标签顺序检查 |
| `tests/test_fcx_font_fix.py` | `v012` FCX 空格复用、别名同步与 1,020 上限防回归 |
| `tests/test_unified_font_v013.py` | `v013` Unifont 字符选择与消费者保护（缺 `unifont-18.0.01.hex` 时自动跳过 4 个字形用例） |

```powershell
python -B -m unittest discover -s tests -v
```

## 技术文档入口

请参阅 [docs/README.md](docs/README.md)（共 9 篇脱敏中文文档）。
