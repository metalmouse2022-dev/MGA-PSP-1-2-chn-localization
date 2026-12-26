# ULJM05047 字库与中文小样

## v013补记：大字与注音统一使用Unifont 18

按主人指定，所有已汉化普通GCX正文汉字和中文标点统一使用GNU Unifont 18.0.01默认中文字形。其汉字字形原生16×16，直接放进18×18字格、四周各留1像素，不缩放；原正文字符步进、渲染器及日文原字形不变。中文注音也用同一字源，继续走游戏原有缩小采样。没有把10×10 FCX卡牌小字改用大字字体。

基于v012逐格处理70个GCX、7555个已译槽，7421槽映射变化、2037种汉字/标点，无缺字；2256处注音引用同一字源。11,471个原始字形、非目标文本及过程区保护；所有被重用的旧追加格已核查消费者。严格独立回读检查108,328次字形字节，全部15,044资源槽扫描，FCX与v012完全相同。ISO维持所有LBA，70个目标归档变化，462文件回读通过。

离线小样：`work/fontstyle-v013/comparison.png`（本地生成物，未上传），用于看风格、复杂字、标点、注音与基线参考；不模拟游戏描边/调色板。交付镜像 `output/MGACID2_ULJM05047_zhCN_font_v013.iso`（未上传），SHA-256为`d88ca915d4790b7acf335245dd956a2bb9aa9ead03781c349ecd57b532113805`。运行与主人验收pending；详细证据及一次验收清单见[字体v013记录](18x18大字统一Unifont-v013与新增验收清单.md)。

## v012补正：FCX小字不能直接沿用普通GCX分段结论

主人实测截图和原点阵对照确认FCX超过1020后的字形折回首段。普通GCX的bank2/4/6静态规则不构成该小字路径的运行证明。v012已对2200槽批量重映射114个在用跨段字形，固定到经引用核验的首段空位，文字与在用点阵不变；1020上限已加入小字追加器。详见[小字修复清单](小字跨段修复v012与合并验收清单.md)。新镜像仍待运行验收。


验证日期：2026-11-05。所有结论绑定 `reports/source_inventory.json` 的日版镜像。此文只记录离线结构与点阵检查，尚无游戏内显示证据。

## 实际来源与尺寸

- `stage/init/_zar → DAR → resident.dar → keepfont.row / keepfont_mini.row` 是公共字形。ROW 含 224 个 ASCII/半宽假名可变宽字形，以及 194 个全宽假名/符号。普通字形的画布高 18、小字高 10；ROW 前半段变宽表每项 4 字节，后半段全宽区域位置由第二个 u32 指定。
- 各场景 `scenerio.gcx` 内嵌本地汉字字体：GCX `fontDataOffset` 处的 u32 为位图字节数，紧接 18×18、2bpp 字形，每字 81 字节。
- `init/res_rsrc.fcx` 的本地字体是 10×10、2bpp，每字 25 字节；原版 13,100 字节，即 524 字形。
- 每字像素按从左到右、从上到下连续排列，每字节四像素，最高两位在前。0 透明/黑底、3 最亮；保留原有的四级像素表示，不修改旧字形。
- 必须满足 `fontDataOffset + 4 + fontByteLength == procOffset`。GCX 的 font 区后接脚本过程区，字体长度与过程偏移分别更新。

脚本字体统计与完整点阵总览见 `reports/font_inventory.json`、`work/font/`。72 个 GCX/FCX 输入中 71 个有字体；`lobby/scenerio.gcx` 没有字体，明确跳过，不把它的过程内容当字体长度。

## 字码不是 CP932

实际资源含 `81 17`、`8C 00` 等标准 Shift-JIS 无法按同一规则解释的组合。BOOT 字体解析代码由另一研究单元静态核查，当前已证实：

- `81xx`、`82xx`、`83xx` 指向公共假名/符号字体，`80xx` 走公共 ASCII。
- 本地字形从 `8C01` 起，0 起算字形索引为 0。低字节分页跳过 `00`：`8CFF → index 254`，`8D01 → index 255`。
- 每 1,020 字形后切到新的本地字体 bank：`8FFF → index 1019`，下一字是 `9401 → index 1020`；再下一组从 `9C01 → index 2040` 开始。**不能**直接用 `0x8C00 + 全局序号` 编码。
- BOOT 字体 setter `vaddr 0x9B580` 在 a1=2 时建立 bank 2/4/6，指针分别是字体数据开头、`+1020×glyphBytes`、`+2040×glyphBytes`。生成器最多允许 3,060 个本地字形，超出显式拒绝。
- 原有 `xx00` 引用的含义/别名保留，生成器不会生成 `xx00`。

字码推导依据及公共字符完整契约由 `docs/gcx-reference.md` 维护；此处不把 OCR 结果当作日文原文证据。

## 中文字体选择

本地像素字体目录（可通过环境变量 `MGA2_FONT_ROOT` 指定）已盘点：Fusion 原生 10/12、目哉原生 12、Ark 原生 12、小点阵原生 8 等，没有已证实的原生 18 点阵。目哉 `MuzaiPixel.kbitx` 的 emAscent=10、emDescent=2，不能因为能按 18px 绘制就称其原生 18。

主人随后授权查找并下载合用 18×18 字形。实际采用作者网站提供的 UCS fonts CJK supplement：

- 官方说明：<https://www.cl.cam.ac.uk/~mgk25/ucs-fonts.html>
- 下载：<https://www.cl.cam.ac.uk/~mgk25/download/ucs-fonts-asian.tar.gz>
- 本机位置：`reference/fonts/ucs-fonts/18x18ja.bdf`，Unicode 编号，19,168 字符，FONTBOUNDINGBOX=18×18、PIXEL_SIZE=18。
- 源字体明确说明：16×16 汉字四周各留 1 像素空白；按原生点阵直接复制，不缩放、不平滑。
- BDF 内许可声明为 `Public domain font. Share and enjoy.`，原下载包 SHA-256 见同目录 `source.json`。字体文件本身 SHA-256 为 `12bc0c0a4d64d760ed61d21e0b05c69e2d5da9e7ad1599549febbe22ce68baa2`。
- 同包 `18x18ko.bdf` 仅作为已下载参考；当前默认不混入不同地区字形。字体以 Unicode 的简体字码索引，禁止为凑字库将译文批量转成繁体。
- 卡牌小字继续使用主人指定目录中的 Fusion Pixel 10px 简体版本，已按相同 SHA-256 复制到 `reference/fonts/fusion10/` 便于工程复现；原生 10px 直接光栅化成游戏 10×10 点阵。TTF cmap 先检查真实字形，不依赖系统回退。官方 `LICENSE-OFL` 已一并保存，许可为 SIL Open Font License 1.1。

初步 47 个中文常用/小样字符在两种字源均有非空字形，无裁切。另对 GB2312 全部 6,763 个汉字做 BDF 18×18 编号覆盖检查，0 缺字（`reports/font_gb2312_coverage.json`）；这只说明该字集存在，不代表全部游戏文本已转换或字体已游戏内通过。后续每次构建仍按实际译文字集检查覆盖。

## 追加策略与工具接口

`tools/font_probe.py` 提供：

```python
from font_probe import append_glyphs
rebuilt, ledger = append_glyphs(original_gcx, characters, small=False)
# FCX 使用 small=True。
# ledger['mapping'][char]['code'] 是可写入资源文本的双字节十六进制。
```

追加在原字体末尾，保留原字形、原文本表、原脚本过程内容，更新 font byte length 和 procOffset。不占用/覆盖已引用旧码位，不依赖尚不完整的日文 Unicode 对照表。真实追加 31 字形测试已验证旧字体与旧过程字节不变，空追加与原文件全字节相同；title 与 FCX 各追加 96 字形也通过结构回读。此测试没有证明游戏在运行时一定加载新字形。

缺字、空白字形、画布裁切、字体/过程边界矛盾、超过已核实字库容量均抛错停止，不替换问号或删字。

运行字体盘点：

```powershell
python .\tools\font_probe.py inspect
```

尚需模拟器小样确认新字形实际读取、基线/行距、显示宽度、较长文本和换行。普通字体与卡牌小字必须分别检查。

## v007源字形核对补记（2026-11-05）

glyph28为民、29为主；58/1396实际是民主刀，与共和刀配对。原先按熟悉的武器名称将其强制归一化为居合刀的假设已被原字形及日文卡表推翻，代码中的归一化已撤销。冻结旧源快照保留在work/cards-review-v007/source-before-minshu-fix.json。

本轮在accepted v006r2上增量修订，未重新排列字体。纠正原字形Unicode别名之前，先扫描全部2200槽，确认旧8c1d仅被本次显式审定的58/1396使用；移除错误居别名并保留民的真实字形解释。所有1128个已验收字形像素不变，只追加23字。不能靠单格OCR或熟悉词语代替完整名称与上下文核对。
