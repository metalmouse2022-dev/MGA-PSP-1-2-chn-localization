# ULJM-05047 的 ZAR / DAR 容器

验证日期：2026-11-05。本文仅适用于本项目 `0224.iso` 提取出的日版资源，不把格式推广到其他游戏或地区版。

## 已验证结构

资源路径是 `PSP_GAME/USRDIR/stage/<stage>/_zar`，共 71 个。每个 ZAR 开头为一个小端 `u32`，值等于完整解压数据的字节数；其后恰好一个 zlib 流。所有源文件的流都有正常 EOF、无未消费数据、无额外尾部。解压后是 DAR。

DAR 开头为小端 `u32` 成员数量，随后顺序放置成员。每个成员依次为：

1. ASCII 文件名和一个 `00` 结束符。
2. 按 DAR 内绝对偏移对齐到 4 字节，读取小端 `u32` 文件长度。
3. 按 DAR 内绝对偏移对齐到 16 字节，读取该长度的文件内容。
4. 内容后另有一个 `00` 分隔字节，下一成员的文件名从这个字节之后立即开始。

末成员之后恰好到 DAR 结尾；未知尾部拒绝。文件长度不包含额外分隔字节。对齐基准是当前 DAR 的起点，不是外层镜像偏移。原样构建保留全部原始文件名、对齐填充、顺序和分隔符。

顶层常见成员包括 `data.cnf`、`cache.qar`、`cache.dar`、`scenerio.gcx`、`<stage>.rlc`。`init` 还有 `resident.qar`、`resident.dar` 和 `res_rsrc.fcx`。`cache.dar`、`resident.dar` 使用同一套 DAR 规则；本轮扫描总共 142 个 DAR、3,051 个成员。QAR 内部格式不在本工具的已验证范围，作为未知成员完整保留。

## 工具与复现

在项目根目录执行：

```powershell
python .\tools\archives.py extract
python .\tools\archives.py verify
```

提取输出是 `work/nested/<stage>/_top/` 的顶层文件，以及 `work/nested/<stage>/cache.dar/`、`work/nested/init/resident.dar/` 等嵌套文件夹。已有同名文件必须字节相同，否则拒绝覆盖。

验证结果保存在 `reports/archive_validation.json`。71 / 71 个 ZAR 重新以 zlib level 6 压缩后，与源 ZAR 的每一个字节相同；142 / 142 个 DAR 原样重建也逐字节相同。这证明本批原样回环成功，不证明改变大小后的成员搬迁安全。

固定大小替换示例：

```powershell
python .\tools\archives.py patch --format zar --source .\original\extracted\PSP_GAME\USRDIR\stage\init\_zar --member 'resident.dar::keepfont.row' --replacement .\work\font\keepfont.row --out .\work\patched\init_zar
```

`--member` 使用 `::` 分隔嵌套 DAR 名称。必须给出与原槽恰好等长的完整成员，较短和较长都拒绝，不会截断或自行补零。源与输出不能是同一文件，输出存在且不同时也拒绝覆盖。

供其他工具导入的接口为 `parse_dar(data)`、`decode_zar(data)`、`encode_zar(payload)` 和 `replace_path(dar_data, ('resident.dar', 'keepfont.row'), replacement)`。`parse_dar` 返回的 `DarArchive.rebuild({name: bytes})` 支持一次合并多个等长成员替换。

## 验证边界

本轮已经用真实成员检查等长改动回读、全部非目标字节保持、过长/过短拒绝、截断流拒绝及不明尾部拒绝。ZAR 压缩后的文件长度可能变化；写入 ISO 前必须另行检查目标文件容量及 ISO 固定布局条件。本报告属于离线容器验证，没有执行模拟器或游戏内验收。

## 有界增长入口

`rebuild_resized(dar_bytes, {'scenerio.gcx': gcx_bytes, 'res_rsrc.fcx': fcx_bytes})` 返回 `(new_dar_bytes, layout_report)`。仅允许这两个已定位的顶层成员；按原顺序重建名称、长度、4 / 16 字节对齐和末尾分隔，保留所有非目标成员 payload。返回的布局报告记录每个成员的旧 / 新长度、payload 偏移和 delta。`replacement_path_resized` 只接受一个顶层名称；嵌套 DAR 和 QAR 搬迁明确拒绝。以真实 init DAR 给 GCX 人工追加 16 字节的容器测试，已验证后续成员 delta 为 16 且非目标 payload 相同；这不是脚本运行验证。

ISO 构建工具是 `tools/build_iso.py`。默认只接受等长文件，独立复制源 ISO 后按原 LBA 写入；不重排目录。输入 JSON 示例（路径相对 JSON 所在目录）：

```json
{
  "source_sha256": "与 reports/source_inventory.json 一致的底本哈希",
  "replacements": {
    "/PSP_GAME/USRDIR/stage/init/_zar": "patched/init_zar"
  }
}
```

若明确使用 `--allow-file-growth`，增长项须写为 `{"path":"patched/init_zar","new_size":实际新长度,"max_size":允许的长度上界}`。`max_size` 可以等于新长度。工具从原 ISO 的文件、目录、系统区、卷描述符和各路径表建立占用区，验证目标 LBA 不变、扩展不跨下一占用区、扩展消费的原字节全部为零。然后更新所有匹配父目录 record 的长度 LE 和 BE 字段；不改变目录位置。当前有界增长仅支持本项目无补充目录树的 ISO，不推广到 Joliet / enhanced ISO。

显式 `--allow-file-resize` 与旧 `--allow-file-growth` 共用同一入口，现在也支持压缩文件缩短；同样要求 manifest 给出 `new_size` / `max_size`，更新目录 LE / BE，LBA 不变。缩短后不清零旧尾部，旧尾部属于逐字节比较的非目标区域。只在实际增长时读取 / 消费全零间隙。合成 ISO 的 35→10 字节缩短已通过，旧非零尾部完整保留，独立 pycdlib 核对新长度、内容与原 LBA，证据在 `work/roundtrip/iso_fixture/verification_shrink.json`。

```powershell
python .\tools\build_iso.py --inventory .\reports\source_inventory.json --replacements .\work\sample-map.json --check-only --allow-file-growth
python .\tools\build_iso.py --inventory .\reports\source_inventory.json --replacements .\work\sample-map.json --out .\output\sample.iso --report .\reports\sample-iso.json --allow-file-growth
```

构建后逐文件用 pycdlib 回读 SHA-256、LBA 和长度；逐字节比较全部未授权区域，包括目录非目标字段、空隙、文件尾扇区和镜像尾部；构建前后再核源 ISO 哈希。全部通过才将 `.partial` 改名为指定新 ISO。输出与报告已有同名文件时拒绝覆盖，失败的 `.partial` 不算交付产物。

真实 ISO 容量检查结果：init 的 `_zar` 原长 4,227,758 字节，下一占用区前容量 4,259,840 字节，之间 32,082 字节全部为零。title / tu0000 / st0000 / intermission 分别还有 28,826 / 19,175 / 24,469 / 28,672 字节全零间隙。容量仍由每次构建重新核验。

53,248 字节的独立合成 ISO 已验证等长构建与文件实际增长的 LE/BE 更新、非目标文件回读和源保持，证据在 `work/roundtrip/iso_fixture/verification*.json`；合成测试不等于本作运行通过。
