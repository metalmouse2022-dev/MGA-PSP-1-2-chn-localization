# GCX 参考核查（2026-11-05）

本文件只记录上游源码与文档证据；本项目镜像中的实际结构、编码和字库仍须独立核验。

## 来源与固定版本

- [Jayveer/Gcx](https://github.com/Jayveer/Gcx/tree/28b3926ad1b441e9e93b9db5e24c1b578a595e38)：commit `28b3926ad1b441e9e93b9db5e24c1b578a595e38`（2021-02-24）。源码快照见 `reference/Gcx/`。
- [KCEJ_Wiki GCL](https://github.com/metalgeardev/KCEJ_Wiki/blob/7f1ab04826b714fe721922b045dd9e2080fbfc7e/common/gcl/readme.md)：仓库 commit `7f1ab04826b714fe721922b045dd9e2080fbfc7e`；该文件 Git blob `2ddc5e11512284d8aaa465d58f5902b8efc5f92e`。快照见 `reference/KCEJ_Wiki/common/gcl/readme.md`。
- 下载通过 GitHub 连接器只读 API；没有上传游戏数据。文件来自 UTF-8 文本接口，本地快照末尾换行可能规范化；`reference/source-manifest.json` 的 blob 值标识上游，不是本地文件 SHA-256。
- Gcx README 声称 MIT，但本次仓库树没有 LICENSE.md；本地研究可继续，公开再分发前需核实许可文本。

## 已确认的工具边界

README 将 AC!D 1 与 2 列于 `-mgs3` 模式。实际游戏枚举只有 MGS3/MGS4，并无 AC!D 专用检测。`CLI::setCommand` 改变全局 GAME；`Decompiler::readParam` 以 GAME 选择单字母参数形式（MGS3）或 24 位名称哈希形式（MGS4）。

`CLI::compileFile` 仅打印 `compile is not currently supported`，没有编译、字符串替换、字库编码或重封实现。`-res` 逐资源输出编号 .bin；普通 .gcl 输出保留 `$strres:n` 引用，不会把全部资源自动转换成可译文本。

因此应复用格式线索，开发保留原布局的资源回填器；不应把反编译出的 GCL 当成能够重新编译的中间格式。

## GCX 容器（Gcx 源码采用的解释）

对应 `mgs/script/gcx.h`、`mgs/script/gcx.cpp`。

1. 文件 0x00 为 LE u32 timestamp。
2. 0x04 起为 LE int32 procedure table，到 0xFFFFFFFF 结束。每项低 24 位是 procedure 区内偏移。
3. 终止表项之后为 blockStart，其开头是 5 个 LE u32：

| 相对 blockStart | 字段 | 源码含义 |
| --- | --- | --- |
| 0x00 | procOffset | procedure 区位置 |
| 0x04 | resourceTableOffset | 资源表位置 |
| 0x08 | stringResources | 资源数据区位置 |
| 0x0C | fontDataOffset | 资源数据区结束；后续区被命名为字体区 |
| 0x10 | seed | 资源区 XOR 种子，0 表示源码不解密 |

资源数 = (stringResources - resourceTableOffset) / 4。每项 LE u32；低 24 位相对资源数据区起点，而非文件起点。最高字节等于 0x80 时，`isScriptResource` 返回 false，其他值为 true；这不是足以单独识别自然语言/图像/脚本的完备类型表。

解密覆盖 [blockStart + stringResources, blockStart + fontDataOffset)：

```python
seed = (seed * 0x7D2B89DD + 0xCF9) & 0xFFFFFFFF
byte ^= (seed >> 15) & 0xFF
```

每处理一个字节先更新 seed。XOR 对称，保留原 seed 可原样加密回去。上游解密后直接将内存 seed 改为 0；此副作用不能照抄到“原样回环”构建器。

procedure 区：blockStart + procOffset 处有 LE u32 mainProcOffset；procStart = blockStart + procOffset + 4。mainProcOffset 相对 procStart，mainProcSize 位于 procStart + mainProcOffset，主过程数据再向后 4 字节。

**必须修正的导出风险：** `Gcx::getResourceSize` 使用 `idx == numResource` 判断末项，但调用只遍历 0..numResource-1。末项实际读取资源表后一项（即资源数据），不能信任其长度；即使改比较式，末资源结束也必须用 `fontDataOffset - stringResources` 转换到资源区坐标。独立解析器须检查非降序偏移、共享偏移、全部边界与末项，拒绝异常，不能机械照抄。

`fontDataOffset` 只是上游字段命名；源码不解析字库，不证明所有游戏均在该位置使用相同字形格式。

## 文本、引用与长度线索

对应 `decompiler/decompiler.cpp`。

- type 0x07：后跟 u8 length，然后 length 个原始字节；最后一个字节被 `readString` 弹出。源码未验证终止字节且未转码，仅将原字节输出。
- type 0x0E：后跟 LE u16 资源编号，打印为 `$strres:n`。源码对大于 0x8000 的编号留有 TODO，不能据此视为已完整支持。
- 24 位标识哈希、变量码和脚本参数是结构数据；普通字符串、资源串并非同一种格式。
- command/proc/param 等 tag 的长度位于低 nibble：0x0D 后取 u8 长度，0x0E 后取 LE u16 长度；其他低 nibble 直接作为长度。command header 另有最高位扩展的 1/2 字节长度规则。
- EUC-JP 字典用于恢复标识哈希；不等于所有游戏显示资源均使用 EUC-JP。

Wiki 说明 GCL 源码用 EUC-JP，且列出日版 AC!D 2 ULJM-05047 脚本时间戳原始字节 `5F FE 42 43`（LE 0x4342FE5F，2005-10-04 22:12:47 UTC），欧美/韩版为 `8E EB 8F 43`。此表可作地区辅助证据，仍以 PARAM.SFO、UMD_DATA.BIN 与实际脚本为准。Wiki 没有提供 AC!D 2 游戏文本字库映射或回填规则。

## 本阶段工程建议

- 找到 GCX 时先按上述头和资源区完整边界验证，然后导出原字节和绝对偏移；少量探测不同编码，先做无修改加解密回环。
- 先在已确认的资源槽内等长/缩短回填，保留终止符、未用字节及全部未知区。非零位移搬迁需要另证其全部引用机制。
- 不需要先完成 GCL 编译器；资源串与字形问题可以独立推进。
- 所有显示编码、字码到字形对应和非 ASCII 控制码须以本镜像验证；不从上游“支持 AC!D”推定已支持中文。

