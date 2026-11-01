# 完整一圈背景光子 bb̄ 顶点的在壳 Ward 检查

2026-10-31，真实服务器实验。已验证的是 **背景光子 1PI 顶点的在壳纵向恒等式**，包括 QCD、电弱和所需的 bottom 场反项。它不是整个 e⁻e⁺→bb̄ 的所有 Ward 身份、完整离壳顶点、规范参数独立性或 UV/IR 验收。

## 被测对象和完备投影

`generate.wls` 从 `SMbgfQCD_Anglerfish_Modified` / `Lorentzbgf` 新生成 `V[10] -> F[4,{3,1}], -F[4,{3,1}]`，量子规范 ξ=1、单位 CKM，不将内部轻子质量置零。直接按无 `Propagator[Internal]` 桥线选取一圈 1PI 拓扑，完整保留模型允许的插入；4 个候选拓扑中只有三角拓扑有非零插入：8 个 EW 图和 1 个 QCD 图。另生成 7 个 bottom 自能图、1 个局部顶点 CT、1 个局部自能 CT、1 个树级顶点。生成报告本身的 `ward_verified` 为 false。

动量为 `p1=q=p_b+p_bbar`、`p2=p_b`、`p3=p_bbar`，`p_b²=p_bbar²=mb²`。收缩后的物理在壳自旋双线只含两个独立外向量。Dirac 代数先将它降到 `{1,/p_b,/p_bbar,/p_b /p_bbar} × {1,γ5}`，再用两端 Dirac 方程，故纵向振幅的基是 `{ubar v, ubar γ5 v}`。对应实际投影 Gram 为

```
diag(2 (s-4 mb²), 2 s),    det = 4 s (s-4 mb²).
```

这里赝标量投影使用 γ5 的 Dirac 共轭 `−γ5`。原点 `s=6561, mb=4.18` 非退化。此完备性限于该**在壳纵向**对象；不推及任意离壳 Dirac form-factor 基。迹由 ABISS 的 Kreimer 实现处理，reading point 固定在 outgoing bottom；实际检查全部 D6/D8 积分维数通道为零，没有人为丢弃维数余项。

`project.wls` 保留每个实际 FeynArts chain、所有前因子、SU(3) 颜色有限求和及分母，通过 `MatrixTrace` 求迹。没有电子流参与，因此不会被电子流的守恒平凡地乘成零。`reduce.wls` 由真实分子消去分母，再用圈动量平移和

```
2 k.q = D1 - D0 + m1² - m0² - q²
```

约化 rank-one bubble；tadpole 与 bubble 保持独立符号。没有把 Ward 恒等式放进替换规则。实际源码相位给出的身份是

```
q.vertex + EL gAd [selfenergy(p_b)-selfenergy(-p_bbar)] = 0,
gAd = +1/3 = -Qb.
```

两个投影均符号精确归零，而 EW 裸顶点的赝标量投影本身非零。

## CMS 场反项问题与隔离修正

原模型 `SMbgf_Anglerfish_Modified.mod` 第 785–786 行的背景光子 vertex CT 仅含 `dZfL1/R1`，电荷与背景光子场的组合已简化。第 1013–1027 行的 fermion two-point CT 则保留 `Conjugate[dZfL1/R1]`。原模型的 CT 身份产生实际非零余项

```
EL gAd mb s [(δZL-δZR)-Conjugate[δZL-δZR]].
```

这符合 Hermitian 实参数场重整化写法，却不能直接用于这里的 CMS。独立理论依据是 [Denner 等，hep-ph/0505042，PDF 第 28 页，式 (4.11)–(4.12)](https://arxiv.org/pdf/hep-ph/0505042)：CMS 中费米子与反费米子采用同一个复场重整化常数，不对其做复共轭或取实部。式 (4.12) 保留质量；对于稳定 massive bottom 的 L−R 差，公共导数项相消。背景光子身份与 BFM 场/电荷关系见 [hep-ph/9410338，式 (36)、(45)](https://arxiv.org/pdf/hep-ph/9410338)。

`cms_field_ct.wl` 仅对 **bottom 局部两点 CT** 中的两个共轭常数作解析延拓，保存实际原始与派生表达式。没有修改 vendor、原归档、质量、耦合，也不对共轭振幅应用该规则。延拓后 CT 身份精确为 `{0,0}`；原 Hermitian 表达式作为非零负对照保留。这不是任意删除 `Conjugate` 的规则，更不是整个模型已完成 CMS 审计的声明。

## 实测证据

所有路径相对于服务器工作根 `/mnt/WG1/ziyanghuang/agent_build`：

| 阶段 | 证据目录 | 结果 / 实际作业时间 |
|---|---|---|
| 新生成完整对象 | `experiments/goal_5h_20261031/bbward-a1` | 9 vertex + 7 SE + CT；12.45 s |
| 实际两投影及左右 SE | `experiments/goal_5h_20261031/bbward-c1` | Gram 精确、全部投影完成；16.25 s |
| 裸身份符号约化 | `experiments/goal_5h_20261031/bbward-reduce-b1` | 26 checks，两个残差精确 0；38.07 s |
| OS CT 数值与 CMS 身份 | `experiments/goal_5h_20261031/bbward-numeric-b1` | 12 checks 全过；11.32 s |

数值原点为 `s=6561 GeV², mb=4.18 GeV, μR=1 GeV`，CMS 质量取原消费者的精确有理输入。反项来自只读原库 `/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m`，耦合来自 `/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m`。积分通过独立 Feynman 参数对数矩计算，未用反项反推或拟合 MI。归一化保留原 `μ^(2ε)/(2π)^D`，参考积分使用 raw `d^Dk`，固定外色；没有额外颜色和、自旋平均或 `2 Re`。

QCD/EW 分开检查 ε⁻¹、ε⁰，两投影均达到预定 scaled error `<10^-15`。EW 非零项相消到当前输入数值精度，报告的零精度约 64–66 位；报告明确区分**数值零**与**代数精确零**，不把它解释为物理结果已有 64 位独立准确度。

省略 vertex CT 的负对照留下

```
(976.1497090829862 + 20.4783259759130 i)/ε
- 7619.958015728397 - 143.6028853752591 i.
```

原 Hermitian 两点 CT 在 CMS 的身份残差为

```
-20.4783259759130 i/ε + 143.6028853752591 i.
```

另保留了错误动量的未积分非零表达式，但没有将其宣传成已完成积分的负对照。

失败尝试没有覆盖：`bbward-a1/project_report.json` 捕获 `AmpSquare` 未关闭人工标量测试流；`bbward-reduce-a1` 捕获未化简的共同 `(2π)^D` 幂；`bbward-numeric-a1` 捕获 QCD CT 的二索引外色对象尚未映射，数值验收诚实失败。对应修复均是显式接口处理，没有放宽物理判据。

## 复用入口

下列是 **JobRunner 提交 argv 示例**，脚本本身不提供 Linux 写入隔离。必须由现有受限 runner 提交，绑定 CPU100；`NEW_*` 目录须为新 attempt，旧报告不可覆盖。

```text
scripts/bbbar_ward.py --root ROOT --output NEW_GENERATION --stage generate
scripts/bbbar_ward.py --root ROOT --output NEW_PROJECTION --source NEW_GENERATION/work --stage project
scripts/bbbar_ward.py --root ROOT --output NEW_REDUCTION --source NEW_PROJECTION/work --stage reduce
scripts/bbbar_ward.py --root ROOT --output NEW_NUMERIC --source NEW_REDUCTION/work --stage numeric
```

`numeric` 通过前两阶段的真实 wrapper 报告追溯实际 CT 源。各阶段输出保留 source、report、stdout/stderr 和表达式文件；模型 API 不参与这个实验。标量/赝标量接口可用于后续 Z/Goldstone 身份，但当前 reducer 的相同外侧质量三角路由假设必须先重新核对，不能直接泛化。
