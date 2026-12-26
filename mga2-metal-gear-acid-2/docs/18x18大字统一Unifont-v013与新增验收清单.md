# 18×18大字与注音统一字形 v013

2026-11-06主人确认“已测试，v13很完美，”，本版在主人实际测试范围内验收通过，作为后续回退基线。证据见`reports/acceptance-v013.json`。下面保留构建时检查记录；原待验收清单无须无理由重复执行。

## 目标与版本

本版按主人指定，将已汉化的18×18正文汉字及中文标点统一改用 GNU Unifont 18.0.01 默认中文字形。字源原生16×16，四周各留1像素放入游戏现有18×18字格；正文步进和引擎不变。注音取同一字形并继续走原版缩小采样，不另换字体。

新镜像：`output/MGACID2_ULJM05047_zhCN_font_v013.iso`  
SHA-256：`d88ca915d4790b7acf335245dd956a2bb9aa9ead03781c349ecd57b532113805`  
回退镜像 v012 保留：`output/MGACID2_ULJM05047_zhCN_text_v012.iso`  
Unifont 字形源 SHA-256：`2ab7801c809b76541a10b25858c1a962bdb650eee56b4c7df1f325b56e3955ee`

离线对比小样：`work/fontstyle-v013/comparison.png`（本地生成物，未上传）。样张覆盖常用字、复杂字、中文标点、描边/基线参考线和正文加注音；左侧是v012跨场景旧字形，右侧是统一字形。它是点阵预览，游戏调色板、描边与窗口位置仍需实际运行验收。

## 应用范围和保护

- 扫描70个含18×18字库的GCX，7555个已译槽；实际应用到7421槽、2037个不同汉字/标点，没有Unifont缺字。所有2256处注音继续用原版字形缩小路径。
- 只把汉字和中文标点映射到Unifont。日文原生字形、英文、数字、按钮、图标、控制码、正文内容与换行保持；FCX卡牌小字全文件与v012一致，维持10×10及v012跨段修复。
- 保留11,471个原始日文字形；所有被替换的既有追加格逐格证明其消费者仅为本次同一汉字的中文槽。非目标槽与脚本过程数据不变，没有改引擎或存档。
- v012保持原样可回退；原始ISO亦未改。字库许可文件与下载来源保留在`reference/fonts/unifont-18.0.01/`。

## 离线验证

- 独立审计扫描15,044个资源槽、全部70套普通字库与9421个跟踪槽；108,328次字形字节比对通过，FCX逐字节相同，未跟踪的5623槽保持原字节。
- 462个ISO文件回读成功，LBA保持；只有70个目标场景归档内容改变，其余392个文件逐字节相同。70个压缩包均适配原容量，27个使用较强压缩搜索；未移动文件位置。
- 审计报告：`reports/fontstyle-v013-final-audit.json`；ISO报告：`reports/fontstyle-v013-iso.json`；容量报告：`work/fontstyle-v013-fit-final/compression_fit.json`。
- 以上是离线构建/回读验证，不等同模拟器运行或主人验收。模拟器尚未启动，用户验收待完成。

## 新增游戏内验收清单

使用冷启动后的v013镜像，不读取其他版本制作的即时存档。已验收的教程、卡牌、系统与剧情无需整套重测。

1. 看一段普通对白：核对同一行中简体中文字形粗细、字面大小、上下基线是否一致，长行/换行是否正常。
2. 看一条含中文标点及复杂字（例如“敌方视觉・听觉”“准备行动”）的帮助或菜单文本；确认v012已修复的10×10小字页面仍正常。
3. 看一处带中文注音的文本：确认注音可辨认、与正文位置协调，正文仍为18×18显示节奏。
4. 顺手确认英文、数字、按键图示及原日文角色/专名仍保持原样，没有被统一字形替换。

主人可一次回报：通过；或列出场景/页面、原文片段、表现（基线、过细/过粗、标点、注音或换行）。无需拍摄整套流程。

## 复现命令

```powershell
python tools/build_fontstyle_v013.py --output work/fontstyle-v013-build-final
python tools/fit_sample.py --sample work/fontstyle-v013-fit-final --zopfli-iterations 5
python tools/build_iso.py --inventory reports/source_inventory.json --replacements work/fontstyle-v013-fit-final/iso_manifest_fitted.json --out output/MGACID2_ULJM05047_zhCN_font_v013.iso --report reports/fontstyle-v013-iso.json --allow-file-resize
python tools/audit_fontstyle_v013.py --iso output/MGACID2_ULJM05047_zhCN_font_v013.iso --work work/fontstyle-v013-build-final --report reports/fontstyle-v013-final-audit.json
```

构建从已冻结的v012工作副本开始；复现时目标输出须为空目录/新ISO路径。首轮一次压缩搜索有一个归档超出容量189字节；改用5轮Zopfli搜索后全70包通过，压缩后的DAR负载经独立解压核对与原负载相同。
