# 独立反证审阅：不要将适配风险写成历史计算错误

2026-11-01。只读源文件、现存小 Masters 列表及日志。未执行 Wolfram/Kira/AMFlow，未改变服务器文件。

## 1. SaveResult 的顺序风险成立，但实际 WWg 50 已有规避

原生 `/home/ziyanghuang/ABISS/Abiss-main/Abiss.m:2357–2365` 对既有 `Masters.m` 只比较排序后的集合，不改写顺序；2402–2405 行按内存 `userMasterIntegrals` 的顺序生成系数。因此在“磁盘列表与内存列表集合相同、顺序不同”的条件下，通用 API 缺少保护。`Overwrite` 不是 SaveResult 的选项，也没有专门的“按现有 Masters 重排系数”选项（2329 行）。

但这**不能**作为 WWg 现有系数错误的证据：

- `/mnt/WG1/jiangzhu/WWg_together/50_generate_coefficient.wl:127–134` 从既有 `coefficients/dim4/Masters.m` 读入顺序；若没有，则137–165行统一建立列表。
- 190–200行将这一个列表预写到三个维度的 `Masters.m`；230–239行先在主kernel确定、预写，再让子kernel读回。
- `logs/50_generate_coefficient_20260913_153409.log:3712–3715` 明确记录“既有 Masters 不存在→确定177项→预写”；3720等行记录子kernel读该列表；4101以后实际写出各维度系数。
- 本轮独立静态比较确认 `coefficients/dim4/Masters.m`、`dim6/Masters.m`、`dim8/Masters.m` 全部177项，**顺序完全相同**。
- `/mnt/WG1/jiangzhu/WWg_dim8_kira_together/dim8/Masters.m` 虽集合相同但28个位置不同，此外部列表不在上述50的加载路径中。不能用它取代实际系数旁的 Masters 再断言原结果错配。

一般风险仍会出现在直接调用 `ImportExplicitRules[]; SaveResult[...]` 并复用旧系数目录时。原生 `ImportExplicitRules`（300–315行）按首次出现顺序 `DeleteDuplicates`；`DetermineMasterIntegrals`（346行）则排序。两种入口混用，或重排源积分/规则后继续写旧目录，就可能造成同集合不同顺序。`2L_Tran_g_Z_different_kinematic_point/50_generate_coefficient.wl:53–60` 是未显式统一既有顺序的实际简单调用者。此处确认的是条件性风险，没有复现其历史输出错配。

最小新adapter策略：让“系数列表＋同一有序 Masters 列表”成为一个产物；进入 SaveResult 前将内存顺序设为该有序列表，或在干净的attempt目录首次生成两者。复用旧结果时必须严格顺序相同；若确要换序，显式按MI键对**全部相关系数向量**做同一置换，不只重写 Masters 文件。WWg现有预写法应保留，但不得在无法确认旧系数顺序时先覆盖其 Masters 再跳过旧系数。

## 2. ComputeDimRemAndSave 不是可直接重复的阶段

原生选项只有 `InputName`、`OutputName`、`Overwrite`（1512行）。`Overwrite->False` 在1525–1530行只控制首次备份到 `no_dimrem`，不控制跳过重算；1535行仍读取**当前** `interferences/dim4`；1541–1556行覆盖D4、D6、D8。因此再次读取已经提取过维数余项的D4表达式，不能保证重现第一次D6/D8。将 `Overwrite->True` 打开也不会恢复原始表达式。

这里同样不能推断历史结果已经损坏：两人的 gZ `20_compute_dimct.wl:54` 的确直接调用该函数，没有备份恢复逻辑，但常规外层 `run_all_wl_bg.sh:19–24` 是 **00→10→20→30→40**。10阶段重新生成干涉后再进入20，输入仍可正确。危险路径是该shell提供的 `--from 20`（367–369、387行），或在部分20已完成后直接重跑整个20；本轮没有取得“某历史最终文件因该路径损坏”的证据。

最小可靠续算策略：

1. 将10阶段的原始干涉作为不修改的输入产物；不要从已经过20/30变换的当前D4继续算20。
2. 20阶段的新attempt把这些原始输入复制到私有工作目录，继续调用现有 `ComputeDimRemAndSave`；或调用公开的 `ComputeDimRem[raw]` 并分别保存其三个返回分量，数学实现仍用ABISS。
3. 三个维度输出齐全且可读后，才将该(i,j)标为完成。部分失败的(i,j)从原始干涉重算，已完成者可按明确记录复用。

不建议仅设置 `InputName->"no_dimrem/Contribution"` 直接作用于唯一备份：此API仍会在输入位置执行覆盖D4，可能破坏用于重试的原始备份。

## 3. 后续merge有部分语法检查，但不足以证明坏part被阻断

确实存在后续合并步骤，不能只检查最早的shell非空判断：

- JiangZhu `2L_Tran_g_Z_different_kinematic_point/merge_parts.sh` 及抽查gW/gZ BC内副本按文件名数字排序（55行），保存旧merged备份（67–69行），去掉括号后连接文本（80–94行）。这保证了正常输入时的文件次序和备份，但没有检查目标MI键、数值性、点、维数或ε深度；不可读文件只打印错误（96行），最后仍显示完成。
- Fagnoni `.../AAg+ZAg/s_6561_t_minus_956/masters_dim6/collect_bcs.m:40–49` 用 `Check[ToExpression[...],"ERROR"]`，能发现产生消息的解析/求值失败；这是实际保护。可是失败文件被替换为空列表后，59行仍导出剩余数据，69–70行仅打印失败列表；没有以card规定的MI集合/数目作为成功门槛。可解析的 `$Aborted` 或错误点数值也不能靠这条检查排除。
- 后续 `MIs_rep_dim6.wl` 负责等式转规则，没有新增完整性检查。
- 再往后抽查实际 AAg+ZAg `.../eebb_numerical_results/s_6561_t_minus_956/box/AAg+ZAg/evaluation.wl`：7–13行合并替换表，42/48/54行代入主积分，111–117行输出UV/IR表达式；这个文件没有在合并处验证MI集合完整性或残余未求值对象。它产生可供后续pole审阅的物理结果，但本文件本身不能证明任意坏part都被自动拒绝。

因此准确措辞是：**所读的启动、两种merge、MIs转换与这个消费脚本，没有组成完整自动验收门禁**。这并不排除团队后续Notebook/人工pole检查发现问题，也不证明历史BC有坏part。本轮样本反而显示A1_134三维度每维31个part和merged均覆盖card顺序、没有重复键。

最小补充只需在正式合并前检查预期MI键/有序列表、同point/D0、输出可读且无失败对象、消费者要求的ε系数齐全；检查通过再发布merged。无需新增复杂框架。

## 4. WWg 的“88个未被规则替换的输入”与 SkipReduction

WWg日志3713行记录 `unreduced inputs=88`，50脚本将这些对象与规则RHS积分合成177项列表。这只说明构造的数值积分列表保留了这些对象，**不等于88项数学上错误或绝对不独立**。作为积分表示，它们可以继续交给普通 AMFlow 模式约化求值；不过仅据“文件叫Masters”不能证明可安全启用 SkipReduction。

补查 Fagnoni WWg真实A3_50233的 `BC/log.master001.out`：

- D4：57行实际 `UseCache=True, SkipReduction=True`，170行完成109秒。
- D6/D8：51行实际 `SkipReduction=False`，68行首次 `AnalyticReduction` 到1个master，169行分别完成121/116秒。

路径前缀：`/mnt/WG1/j.fagnoni/AMFlow/NNLO/box/box2L/WWg/s_6561_t_minus_956/{masters,masters_dim6,masters_dim8}/BOX$A3$50233_mw_mb_mt/BC/`。

这里只核查每维的第一个part，不是全部177项；更没有证明这批AMFlow输入与那个补充约化列表逐项完全对应。新adapter需区别“已验证的IBP主积分基/子集”与“待数值求值的积分列表”。尚未证明独立性时保留AMFlow入口约化，不能自动将 `SkipReduction=True` 当作通用提速开关。
