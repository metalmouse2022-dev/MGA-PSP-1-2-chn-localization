# 显式ZAR追加布局与运行闸门

日期：2026-11-06。仅限既定ULJM05001/1.02底版。原版、v005和既有译稿均不修改。固定LBA构建器`tools/acd1_build_iso.py`保持原默认；新入口为`tools/acd1_build_iso_relocated.py`，需要明确指定用途。

主人最新明确“**不用测试，直接推进**”。本次运行路线未完成，已有自有模拟器已关闭，不补写运行passed；使用具名`reports/iso-relocation-runtime-waiver-v001.json`显式授权继续production。此豁免不跳过构建必需的数据完整性检查。

## 原因与边界

当前候选译文的6个代表场景中文字库可放入2040格，但zlib9包超原连续空间约46–77KB。字体码位预算与ISO物理容量是两项独立约束，不能因为点阵能装入就宣称镜像可构建，也不应默认对43包盲目高成本Zopfli。

新布局只允许`/PSP_GAME/USRDIR/stage/<stage>/_zar`作为替换目标。显式搬迁的文件从源物理EOF起按2048字节对齐追加；原extent的数据保留。其他文件仍采用原LBA，若有原位替换，只能使用已证明的原槽/全零连续空间，缩短保留旧尾部。

仅处理一个普通ISO9660目录树，拒绝Joliet/补充树、多extent、扩展属性、交错文件、共享/重叠extent或不明确的文件名所有者。遍历原始目录记录，更新对应文件的LE/BE extent与length；目录、路径表和文件夹位置不移动。PVD的LE/BE volume-space-size改成物理新文件的真实扇区数。

源PVD原先比物理文件多一扇区；追加起点仍是实际EOF，**不先补那一扇区**。探针的PVD新值与实际新物理大小一致。

## 已完成的原payload探针

`output/MGACID_ULJM05001_iso_relocation_probe_v001.iso`

- SHA-256：`9fd9cc5db5a583a057a0dd324b4a399c5846e10ac3703d15e3bd4629edfe0a8d`
- 物理长度：187,607,040字节。
- 只移动下表4个ZAR；每个压缩文件的原字节、zlib、字体、文本均不变，没有私下填充资源或换压缩级别。

| 文件 | 原LBA | 新LBA | 原样payload字节数 |
|---|---:|---:|---:|
| com/_zar | 56992 | 89711 | 425845 |
| prologue/_zar | 62960 | 89919 | 1329767 |
| st00/_zar | 63776 | 90569 | 1489463 |
| title/_zar | 87696 | 91297 | 630056 |

静态证据：`reports/iso-relocation-probe-v001.json`。283/283文件经独立pycdlib哈希回读；四个旧extent内容不变；原183,728,128字节前缀中，除目录/PVD共72字节允许字段外，另外183,728,056字节逐字节一致。新增区域仅为四个目标payload及2048对齐零。双端extent/length/PVD、目录/路径表位置、源镜像SHA保持均通过。

静态报告SHA-256：`7daeb0670c3caf3f5b0697dc2fe74d5d09b76336a0db573b22bae771150dcedf`。

`reports/iso-relocation-selfcheck-v001.json`另记录8项必要检查：唯一所有者通过；多extent、共享别名、重叠所有者、缺运行证据的production、改用另一有效ZAR的假“原样探针”、覆盖已有输出均被拒绝，已有探针哈希不变。

## 运行证据与谨慎结论

`reports/iso-relocation-source-evidence-v001.json`绑定BOOT哈希，确认文件偏移`0x133EF8`为`disc0:/PSP_GAME/USRDIR/`、`0x133F20`为`%sstage/%s/`；大小写不敏感字节搜索没有`lbn`。这些线索支持按路径加载的候选解释，**不能证明不存在数字LBA常量、扇区运算、隐藏读盘路径或overlay内的其他消费者**。

原payload探针只观察到原版标题，新游戏、序章与森林教程/第一战路线未完成；按主人要求已停止进一步运行测试，没有运行通过结论。即使将来有代表路线证据，也不外推全场景或原PSP实机验收。

production闸门读取`reports/iso-relocation-runtime-v001.json`（路径可配置），要求至少：

```json
{
  "schema": "acd1-iso-relocation-runtime-v1",
  "source_iso_sha256": "f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475",
  "probe_iso_sha256": "9fd9cc5db5a583a057a0dd324b4a399c5846e10ac3703d15e3bd4629edfe0a8d",
  "probe_iso_report_path": "reports/iso-relocation-probe-v001.json",
  "probe_iso_report_sha256": "7daeb0670c3caf3f5b0697dc2fe74d5d09b76336a0db573b22bae771150dcedf",
  "passed": true,
  "cold_boot": true,
  "normal_new_game": true,
  "prologue_reached": true,
  "tutorial_or_first_battle_reached": true
}
```

此模板不是已执行结果。运行报告由实际测试方补入截图、路线及局限；工具还会复核静态报告哈希、4个原样payload路径和源哈希，不能拿其他版本的启动证据代替。

当前另有独立显式`--runtime-waiver`通道，只接受本工程具名`reports/iso-relocation-runtime-waiver-v001.json`。它必须记录用户原话、`authorized_continue_without_runtime_test=true`、`runtime_validation=not_completed_user_requested_skip`、`runtime_passed=false`，并绑定原ISO、上述探针及静态报告哈希。waiver不得带`passed=true`，不能冒充运行证据；未显式指定时仍走原默认proof门禁。

使用waiver后，覆盖、装配、ISO及completion报告保留`user_waived=true`、`runtime_passed=false`、运行未完成；静态283文件回读只作为数据完整性结果，不作为运行验收。此次豁免接线只修改代码和文档，按主人要求没有新增测试、探针或模拟器运行。

## 使用方式

探针已存在，不覆盖。复现需新的输出/报告名：

```powershell
python -B tools/acd1_build_iso_relocated.py --inventory reports/inventory-source.json --replacements reports/iso-relocation-probe-manifest-v001.json --purpose layout_probe --check-only
```

全量胶水默认仍固定布局。本次按用户具名豁免直接推进的追加入口为（最终reviewed文件准备好后）：

```powershell
python -B tools/acd1_build_full.py --rows translations/full-input-v004/input.jsonl --translations <最终reviewed.jsonl> --reuse-same-unicode --relocate-grown --runtime-waiver reports/iso-relocation-runtime-waiver-v001.json --version v001
```

`--relocate-grown`仅将超过原连续空间的ZAR列为EOF追加，其他替换仍原位。缺少运行证据且没有显式有效具名waiver时，实际production在写任何游戏文件前拒绝。未提供reviewed的目标同样拒绝，不拿候选/初稿装ISO。正式输出加`_relocated.iso`后缀，manifest和报告记录哪些包搬迁。原字映射默认从当前rows对应prep推导，后续修字时不硬编码旧map版本。

全量分支不放松字体上限、同Unicode许可、源哈希、固定文本槽、raw保护块、非目标成员或全部283文件回读。ISO前缀仅允许目录extent/length、PVD容量以及明确合法原位目标区域变化；所有原搬迁extent仍保留，新区域逐payload/对齐零独立检查。所有输出是独立新文件并拒绝覆盖，回退直接使用既有已验收镜像。
