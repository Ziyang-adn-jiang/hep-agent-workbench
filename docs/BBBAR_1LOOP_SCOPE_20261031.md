# BFM e⁻e⁺→bb̄ 一圈 QCD＋EW：输入库存与物理验收

2026-10-31，首轮只读审计。没有启动科学计算；新增 `fixtures/bbbar_one_loop/ir_operator.wl` 只编码独立公式，不包含振幅数据或拟合。本文区分本机已读材料、服务器直接读取、尚待定位的输入。服务器现有原项目保持只读。

## 应沿用的计算定义

直接依据 `/Users/slybgodh/Downloads/eebb_QCDEW_2loopvirtual.pdf` 第 3–6、8–11 页：

- 外线电子无质量，bottom 质量为 4.18 GeV；保留完整 bottom 质量，不把末态准共线对数当作维数极点。
- 电弱规范玻色子采用复质量方案，`muV^2 = MV^2 - I MV GammaV`；复质量和相应反项的虚部必须保留。
- 电荷采用在壳定义，并将五味强子真空极化的非微扰部分 `DeltaAlphaHad5/alpha` 保持为符号参数。不能混用另一篇 OCEANN 文章的 MSbar 电荷约定。
- BFM，parameter-renormalized tadpole scheme；质量/外腿常数按草稿附录 A 定义。
- Kreimer γ5；外线自旋求和产生的迹要记录 reading point。原始一圈表达、D 维 Born 和 IR 乘积必须使用一致的约定。
- 规范玻色子自能中保留各代带电轻子质量，u/d/s/c 设零；CKM 取单位矩阵。初态外线电子无质量不等于真空极化中电子质量为零。
- 草稿不对末态 bottom 颜色求和。输出应注明是固定颜色的有序干涉、是否含自旋平均及是否已做 `2 Re`；未确定这些约定时不能称其为截面。

建议先点 `s=6561 GeV^2, t=-956 GeV^2`，与原稿及既有 AMFlow 边界相同。此时 `sqrt(s)=81 GeV`、`u=-5570.0552 GeV^2`、`beta≈0.9946596007599461`、`cos(theta)≈0.7070306958754473`，不是阈值或角端点，也不在 Z 共振中心。**不要换成同为 81 GeV 的网格点 `ZPole_s008100_c22`：后者的 t 不等于 −956。**

原消费者使用的复质量是有理数形式的复 `mw,mz` 及共轭 `mwC,mzC`，而 CT 库已经在固定质量输入求值。首轮应直接复用该整套参数表，不从草稿四舍五入的数值重构另一套质量。消费者还给出 `mh=501/4`；草稿参数简表没有列出这个值。

## 已经找到的可复用对象

| 材料 | 路径与实际 schema | 当前判断 |
|---|---|---|
| 一圈 EW＋QCD CT 库 | `/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m`，243889 字节，WL Rule list | 已直接读取服务器内容，是真正一圈常数，不是名称推断 |
| 分离 EW / QCD 常数 | 同根 `EW/1LCT_EW.m`、`QCD/1LCT_QCD.m` | 可按耦合幂分离，也可从合并库提取；装配不能重复加两次同一 CT 图 |
| Born | `/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/born/result_dim4.m` | 已有原消费者实际读取；仍需读取并确认 D 维 ε 依赖和平均/颜色口径 |
| QCD final vertex | `.../NLO/vtx/vtx1L/bbg/result_dim4.m` 与 `result_dim6.m` | 原消费者实际使用；完整一圈 QCD还需配对 bottom 外腿 CT |
| EW final vertex | `.../NLO/vtx/vtx1L/bbV+S/result_dim4.m` 与 `result_dim6.m` | 原消费者实际使用；仅 final vertex 不是完整一圈 EW |
| bottom 外腿 CT 干涉 | `.../NLO/vtx/vtx1LCT/bb1LCT/result_dim4.m` | 与上述 QCD/EW 顶点分别按耦合阶组合；合并 CT 库含两个扇区 |
| 一圈 AA/ZA box | `.../NLO/box/box1L/AA_ZA/result_dim4.m` 与 `result_dim6.m` | 原 BOX 消费者实际使用；还需 WW、ZZ 等完整 box 清单 |
| 原 couplings | `/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m` | 原消费者实际读取；需与现在生成模型的自由耦合映射一致 |
| 其余 NLO 目录 | `/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NLO/{se,vtx,box,combinations}` | 已直接列目录；工程审计负责逐扇区确认完整产物、MI 和消费入口 |

合并 CT 库的九个键是 `de1`、`dMWsq1`、`dMZsq1`、`dMf1[4,3]`、`dMf1[3,3]`、`dZfL1[4,3,3]`、`dZfR1[4,3,3]`、`dZfL1[2,1,1]`、`dZfR1[2,1,1]`。值是含 `EL`、`GS`、`Log[mu]` 的数值 Laurent 表达式，显示有正 ε 到二阶，许多输入数字约 70 位；实际可用位数仍需逐系数评估，不能把文件的标注精度当作独立精度证明。

`de1` 的有限项包含 `EL^3 HoldForm[DeltaAlphaHad5/alpha]/(8 Pi)`。原消费者使用派生替换

```wl
dZe1 = de1/EL;
dSWsq1 = -cw^2 (dMWsq1/mw^2 - dMZsq1/mz^2);
```

本地原消费者证据为 `box_table_assembly_20261026/simple_entry/AAg+ZAg/pole_test_3.wl`，以及 `triangle_goal_design_20260927/evidence/REFERENCE_INTERFACE_CANDIDATE_V2/strict_amplitude_run/pole_test_3.wl`。

两个不能误用的材料：

- 旧 `Script_package_make/.../ir_subtraction.py` 明确只实现 massive-final-state QCD soft 检查，且含另一套 Nc、`2 Re` 和 `Chop` 口径；不能直接充当完整 EW IR 算子。
- 本机 `CMS/BGF2L_QCD_QED/Fermion/Quark/D_Type/BSE/*1LCT*N.m` 虽名称带 `1LCT`，读到的值实际为 `EL^2 GS^2`、从 ε⁻² 开始，是混合两圈自能中的一圈 CT 插入贡献，不能当作本次一圈 CT。

## IR 公式：已发现草稿与源码不一致

PDF 第 6 页经过图像核对，式 (11) heavy 项写成 `-1 + R Log[x]`，式 (12) massless 单极点写成 `+(3+2 I Pi)/eps`。现有 triangle/box 消费者的 heavy 项则是 `-1 - R Log[x]`。必须独立解决这个差异，不能把任一输入直接作为判定真值。

独立依据为 [Armadillo 等，arXiv:2511.20365，式 (6)、(8)–(13)](https://arxiv.org/html/2511.20365v1#S2)：一圈质量为零外腿反常维数为 `-3 Q_i^2`，massive 外腿为 `-2 Q_j^2`，cusp 首项为 4。将其专门化到本过程得到下面的极点，并与 [massive QCD 反常维数来源](https://arxiv.org/abs/0908.3676) 的 QCD 对应项相容。

定义相对耦合展开 `alpha_s/(4 Pi)=GS^2/(16 Pi^2)`、`alpha/(4 Pi)=EL^2/(16 Pi^2)`，并令

\[
\beta=\sqrt{1-4m_b^2/s},\quad
L_x=\log\frac{1-\beta}{1+\beta}+i\pi,\quad
R=\frac{1+\beta^2}{2\beta},\quad
L_{tu}=\log\frac{m_b^2-t}{m_b^2-u},
\]

\[
\ell=\log(4\pi)-\gamma_E+\log(\mu_R^2/s),\quad
Q_e=-1,\ Q_b=-1/3,\ C_F=4/3.
\]

这里 `Lx=Log[x+i0]`，`x=-(1-beta)/(1+beta)`；虚部采用 `A_loop A_Born*` 的物理 Feynman 支。若存储的是复共轭有序干涉，必须整体核对共轭方向；不能只改某个 box 的虚部来制造抵消。

设

\[
a_s=-2C_F(1+RL_x),\qquad a_2=-2Q_e^2,
\]

\[
a_1=-Q_e^2(3+2i\pi)-2Q_b^2(1+RL_x)+4Q_eQ_bL_{tu}.
\]

在 `S_epsilon=(4 Pi exp(-gamma_E))^eps` 的规范下，展开后仅保留极点的算子为

\[
I_{s,\mathrm{pole}}=\frac{a_s}{\epsilon},\qquad
I_{e,\mathrm{pole}}=\frac{a_2}{\epsilon^2}+\frac{a_1+a_2\ell}{\epsilon}.
\]

QCD 没有 ε⁻² 极点，因为只有 massive bottom 携带颜色；EW 的 ε⁻² 极点来自无质量初态电子的 QED soft-collinear 区域。W/Z/H 的弱作用部分仍必须完整计算，但不另产生质量为零光子式的 IR 极点。

`mu_R^(2 eps)` 是一圈测度/耦合维数因子的一部分；已有 MI/CT/系数已经带它时不能再乘一次。上述算子按原消费者使用的 `S_epsilon` 和尺度因子约定给出。若新适配器采用 `e^(gamma_E eps)` 或其他归一化测度，应先做明确转换，再比较这些 Laurent 系数。

## 有限余项的 scheme 必须明确

单凭极点正确不能确定唯一有限余项。新公式文件同时给出两个定义：

1. `minimal_poles`：上式严格的 Laurent 极点算子，有限系数为零。
2. `factorized_zeta2_candidate`：`exp(eps ell) [a2/eps^2+a1/eps+Qe^2 zeta2]`；QCD 对应 `exp(eps ell) as/eps`。这是明确的另一个有限减除定义，尚未证明与历史完整脚本相同。

二者的有限差分别为 `as ell` 和 `Qe^2 zeta2+a1 ell+a2 ell^2/2`。若定义 `F=A_ren-I Born`，后一 scheme 的有限余项相对 minimal scheme 减去上述差乘以 Born 的 ε⁰ 系数。二者共同的极点乘以 Born 的 ε、ε² 项均要保留。

独立公式接口：

```wl
Get["fixtures/bbbar_one_loop/ir_operator.wl"];
ir = BBbarIRData[s, t, mb, muR, eps];
(* direction=-1 selects the conjugated ordered-interference convention. *)
ir["EW"]["minimal_poles"]
ir["QCD"]["epsilon_minus1"]
```

文件未读取振幅、CT 或拟合数值残差；不能以该文件存在宣称 IR 验收通过。

## 最短可执行路线与分开的验收

1. 保存上述固定物理 profile；复制或引用完整 NLO 产物和精确同点 MI，在 `agent_build` 内装配。按 manifest 区分 QCD final vertex、EW initial/final vertex、AA/AZ/ZZ 自能、完整 EW box，以及各自 CT/外腿贡献，不能只算当前 bbg。
2. 核对 Born 与耦合、颜色、自旋平均、loop measure、γ5 reading point。EW 减除 finite 至少需要 D 维 Born 至 ε²；所有 consumer 系数若含额外 ε 分母，应按其实际 valuation 补 MI 正 ε 深度。
3. **Ward**：比较完整对象左右侧及所声明完备投影；背景光子顶点与费米子自能差、涉及 Z/W 的 Goldstone/混合关系分开记录。固定 ξ=1 通过不是 ξ 独立性证明。
4. **UV**：用独立 UV 标记/UV 提取或明确无 IR 的组合验证 bare＋CT 的 UV 极点；质量为零在壳自能的 scaleless 零不能用来宣称 UV 和 IR 分别为零。若只检查 `A_ren-I_IR Born` 极点抵消，报告为联合 UV/IR 检查，不声称两者已独立定位。
5. **IR**：在归一化统一之后检查完整 renormalized 一圈的 ε⁻²、ε⁻¹ 是否等于独立算子乘 D 维 Born。分别报告 QCD、QED 电荷结构与 full EW；故意删去一个已知必要 CT 或 IR 项应导致非零残差。
6. **Finite**：指定 scheme 后给出 QCD、EW 的有限有序干涉及符号 `DeltaAlphaHad5/alpha` 系数；`2 Re`、颜色与自旋权重如另外应用应另列。选第二个非特殊点及提高精度复核。若仅有干涉产物，明确不能还原完整自旋/螺旋度振幅。

无质量初态电子的 collinear 奇异在虚修正减除后可定义有限 hard remainder，但它本身不是完整可观测截面。若要真实 e⁻e⁺ 截面，需要进一步指定 electron-mass/ISR 或相应初态因子化约定和实辐射；当前用户所需的减除后虚余项可以先保持上述明确 scheme，不必臆造 ISR 设置。

## 尚需补齐或明确的项目

- 完整一圈 manifest、全部同点 MI、原始未干涉振幅及其 γ5/颜色配置是否齐全，需完成服务器逐项库存；文件名不能代替覆盖证明。
- 完整历史 IR 算子的 finite 选择、虚部方向、测度和草稿符号差异尚须与实物及数值验证闭合。
- 若延续草稿 profile，CMS、Kreimer、tadpole、固定色和符号 `DeltaAlphaHad5/alpha` 已有依据，不需要重复让用户选择。若要求一个含所有耦合数值的物理结果，则需补 α、αs、μR、非微扰输入和归一化；也可先交付剥去耦合的系数与符号余项。
- 如果完整振幅只能拿到干涉结果，需要报告这一实质限制；用户确认之前不能把“有序干涉有限系数”改称“完整振幅”。

## eeV 的 D6 缺口可用严格 UV 留数闭合 finite

只读检查 `/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NLO/vtx/vtx1L/eeV/result_dim6.m`：只有一个 massless bubble 和三个 scalar triangle，四个系数均含显式 ε 且剩余因子在 ε=0 正则。因而本次有限项只需各 MI 的 ε⁻¹ 系数，不需要整条 D6 数值输运。

独立 Feynman 参数公式给出，采用 `d^Dk/(i Pi^(D/2))` 测度且 `D=6-2 eps` 时，triangle 的留数为 `-1/2`；bubble 的留数为 `s/6-(m1^2+m2^2)/2`。转换到原 BC 的 raw 测度需要乘 `i Pi^3`。所以本例三角留数为 `-i Pi^3/2`，massless bubble 为 `i Pi^3 s/6`。

现有异点 BC 的 bubble 留数 `90292.34477814509633899872789640373625522685532309516 i` 对应 `s=87362/5`；triangle 为 `-15.50313834014991008773815753355069760111264428294255 i`。该读取核对归一化，不是把异点 MI 整式搬到当前点。

新增 `fixtures/bbbar_one_loop/eev_dim6_pole_rules.wl` 只返回四个**留数**。调用方须核对精确 master 覆盖和每项系数 valuation≥1，再用 `Sum[SeriesCoefficient[c_i,{eps,0,1}] residue_i]` 组装有限部分。不能把未提供的 MI 有限项假设成零并供其他 consumer 使用。
