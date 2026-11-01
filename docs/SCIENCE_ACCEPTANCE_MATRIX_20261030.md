# 科学验收矩阵：已证明什么，尚未证明什么

本表直接核对了服务器实际报告和相应检查脚本。当前已形成“真实生成的一条
top 顶点图 → IBP 约化 → 数值主积分 → 系数装配 → 两个 Ward 投影”的证据链，
以及独立的 Born、物理支路、两圈真空积分、单条 triangle IBP 规则和非零 D6/D8 MI 数值测试。尚无完整重整化
`e- e+ -> t tbar` 一圈或两圈振幅的验收结果。

所有下列运行路径均相对于服务器授权根目录
`/mnt/WG1/ziyanghuang/agent_build/`。`passed=true` 只适用于本行明确给出的对象。

## 验收对象与覆盖范围

| 实验及首选证据 | 实际已经通过的对象 | 独立性、反例或控制 | 精度／ε 阶及不能外推的范围 |
|---|---|---|---|
| **H3** `runs/ew_born_20261030_b/report.json` | 稳定 top、无质量电子、零 Z 宽度的完整 γ/Z Born 平方及两个有序 γ–Z 干涉；3 个角点、显式颜色求和，39 项检查 | 独立显式 Dirac 矩阵与按 Q、T3 构造的手征耦合；额外纯 vector／axial 耦合控制；奇角项非零且与参考一致 | 精确代数相等。仅树级、实质量实耦合和四维 γ5；不验证复质量方案、圈级 γ5、重整化或 Slavnov–Taylor 恒等式 |
| **H4** `runs/absolute_boundary_20261030_c/boundary/report.json` | AMFlow 真实产生等质量一圈 tadpole/bubble 的绝对边界，`m²=1,s=-1`，12 个 ε 样本；实际 C++ 辅助质量流已记录 | 独立 Gamma tadpole、Feynman 参数 bubble；解析参考只用于事后检查，不作种子；严格拒绝 Mathematica fallback | 样本归一化误差 <`1e-40`；MI 的 ε^-1 至 ε² <`1e-20`；未 Chop 的假双极点 <`1e-25`。只覆盖该一圈族和一个 Euclidean 点 |
| **H6** `runs/one_loop_adapter_20261030_b/report.json` | FeynArts/ABISS 实际生成的一条 photon–top QCD 顶点图与 photon Born 的有序干涉；15 个积分目标，13 条非平凡 Kira 规则，回灌到 2 个 master | 积分指数/传播子逆映射与已 shift 的 integrand 精确 roundtrip；真实 Kira 输出与原生 ABISS 系数/MI 向量重构一致 | 这是接口与约化闭合检查，不是每条 IBP 的独立积分证明；roundtrip 不覆盖完整 pre-shift 分子映射。一条 bare 图，不是完整重整化振幅。D6/D8 部分在本图中为零 |
| **H8** `runs/bubble_grid_20261030_a/grid/report.json` | 使用 H4 真边界的双变量 spine/ribs：9 个 Euclidean 点、12 个 ε、108 次 C++ `RegularRun`；交换路径端点一致 | 每点独立参数积分及解析 log moments；另一条路径是同一 DE 的一致性控制，不是独立求解器 | MI ε^-1 至 ε²通过同 H4 阈值。早期报告 scope 的“physical bubble grid”指真实积分对象，**这些点不是物理散射区**。不能推出复杂两圈 grid 的性能或全局精度 |
| **H11** `runs/bubble_threshold_20261030_a/threshold/report.json` | 等质量 bubble 从 `s=-1` 绕阈值到 `s=5,m²=1` 的上下支路，108 次成功输运；真实 `+i0` 有限虚部为正并等于 π/√5 | 独立分区参数积分得到的 Gamma／hypergeometric／Beta 参考；错误支路拒绝、复共轭路径、逆程回种子；直线跨 `s=4` 被真实 solver 拒绝 | finite-ε 样本 <`1e-40`；**Laurent 实际只验 ε^-1 和 ε^0**，未验 ε¹。显式复轮廓选支路，`RegularRun` 只自动细分已有直线段；不是通用自动选路器 |
| **H13** `runs/physics_bridge_20261030_b/report.json` | 同一 H6 图在 H8 九点的实际数值装配；固定颜色 CF=4/3、`I_raw=i π^(2-ε) I_AMFlow`、两个消费系数 ε 估值均为 -1，故有限项需要 MI 至 +1 | finite-ε 先装配再拟合，与 MI 先拟合再卷积；另用参数积分 MI 消费同一图系数。三条路线共享 ABISS 系数，前两条还共享数值样本 | simple pole/finite <`1e-20`，样本 <`1e-40`，未 Chop 假高阶极点受控；一般参数下表观双极点精确抵消。证明消费接口，不是三套独立振幅计算；只在 Euclidean 区，无额外 Nc 或 2Re |
| **H15_c** `runs/ward_vertex_20261030_c/report.json` | 从 H6 实际原图单独抽 top 链，收缩 `q=p3+p4`，以 `R=1,p1slash` 两个非平凡投影检查；14 个真实积分目标、12 条 Kira 规则，正确两投影精确为零 | 不使用已守恒的 electron current；原链非空、未积分投影非零；`qwrong=p3-p4` 两负对照在真实 `d=4-2ε` 下仍非零；12 个通道均无残余 d 符号 | 这是等质量在壳电磁 vector current 的两个投影。未证明投影基完备、任意 gauge 参数或完整 EW Ward/ST。D6/D8 通道本来为零，不能称为非平凡高维 Ward 测试；没有用 CT 修成零 |
| **H17** `runs/vacuum_sunset_20261030_a/sunset/report.json` | 一质量、两条无质量线的非因子化两圈 vacuum 输入的绝对值；双极点系数 1/2；12 ε 样本及 ε^-2 至 ε² | 单独实现的 Gamma 函数参考和两种拟合；真实递归配置含 2、1、0 圈，实际 C++ 流有日志。两个 Gamma 表达式互相化简只是同一参考的代数自检 | 样本 <`1e-40`、Laurent <`1e-20`。该积分可顺次积成 Gamma 函数；AMFlow SingleMass 也利用解析递归，因而**不是一般两圈耦合 DE 的验证**。无外动量、无 ttbar 阈值、最低 ε 阶 -2 是已知输入而非自动发现 |
| **H20** `runs/ward_clifford_20261030_a/report.json` | H15 实际保存 trace 与两条独立推导的一般 d Clifford 分子式精确一致；3 个在壳点×4 个正确/错误投影，12 次显式 4×4 gamma 比较均精确一致 | 不加载 ABISS/FeynArts 的另一个矩阵解释器，保持原 trace 顺序；各样本积分前均非零；独立重读 H15_b，代入维数关系后两负对照各有 2 个非零 MI 系数 | 4×4 数值代数检查限 d=4，一般 d 补充限两条推导式。它检查同一原图的 trace 算法，未另行生成完整振幅，也不扩大 Ward 投影的范围 |
| **H23** `runs/physical_vertex_bridge_20261030_b/report.json` | 同一 H6 图接入 H11 真实 upper-sheet 数据，在 `s=5,m²=1,t=-3/2` 物理点完成数值装配；先独立验证 MI ε^-1 至 ε²，覆盖实际需要的 +1 | 直接分区 log moments 给出正 ε 阶参考，未使用拟合作 oracle；smooth finite-interval 积分有 `1.21e-80` 的截断尾界；三路线比较继承 H13 的共享消费系数限制 | 12 项检查通过，sample <`1e-40`，MI/图指定 Laurent 阶 <`1e-20`。只补这一物理点的 ε 深度与裸图消费接口；仍无 CT、重整化或独立完整振幅比较 |
| **H27** `runs/triangle_rule_20261030_a/report.json` | H6 实际导出 `box$A1$6[0,1,1,1]` triangle 规则，消费 H4 的12组真实 T/B 样本，在 `s=-1,m²=1` 独立验证样本、简单极点和有限项；6项检查通过 | Oracle 为 triangle 的直接 Feynman 参数角积分及 log moments，不调用 IBP/DE；径向积分先在 Re ε<0 定义再解析延拓。错误 `d=4+2ε` 配真实 D=4−2ε MI 的控制偏差至少1.07065，明确被拒绝 | 样本 <`1e-40`，pole/finite <`1e-20`，未 Chop 假双极点 <`1e-25`。这是一条实际 scalar IBP 的独立积分检查；不证明其余14个目标、完整分子、物理阈值区或全振幅。观察到约`2.32e-97`差值不等于97位认证 |
| **H30** `runs/dimension_shift_20261030_a/report.json` | 新生成非零 D6/D8 T/B 绝对边界：每维12个 shifted ε 节点，24条真实 C++ `s=-1→-2` 短段；两维数、两个端点均验证 δ^-1 至 δ²，6项检查通过 | 沿官方 `epsilon_AM=delta+(4-D0)/2` 接口，使用独立 Gamma/Feynman 参数值与 `A^h log(A)^n` 矩；拟合原点为δ=0。D6 seed poles `{-1/2,-7/6}`、D8 `{1/6,41/60}` 明确非零，实际CPP边界与输运均有证据 | 样本 <`1e-40`、指定 Laurent <`1e-20`、假双极点 <`1e-25`；worker63.55056秒。只补非零高维MI数值层，不证明非零ABISS高维系数、振幅消费或Ward。约`5.64e-105`残差不是105位认证；raw转换须为 `i*pi^(D0/2-delta)` |

## 已修复的问题与仍待补的具体缺口

1. **真实 bug 已修复，而非被 `passed` 隐藏。** H3_a 未解析外动量 `SP4` 时失败；H6_a 使用 generic-mass `ApplyRules` 回灌 explicit-mass 规则时失败，改用原生 `SaveResult[ExplicitMasses->True]`；H15_a 的根节点 trace 未被 `ComputeTrace` 遍历时失败，已修 API 形状。原失败目录均保留。
2. **H15_b 的维数符号缺陷需要以 c 为准。** b 错把替换指向 ``Global`d``，包内实际是 ``ABISS`d``。正投影对独立 d、ε 已为零，但负对照物理关系未落实。c 重新执行整条流水线并检查无残余 d；H20 另行验证 b 的负对照。不要把 b 当最终完整验收依据。
3. **H11 → 物理区有限图项的 ε¹缺口已由独立 H23_b 补齐。** H11 自身的 Laurent 判据仍只检查 pole/finite，不能改写其历史定义。H23 使用同一 12 个真实 upper-sheet 样本，以独立参数 log moments 验 +1/+2，再装配图有限项。a 轮 oracle 积分超时保留；b 轮采用显式尾界的有限区间积分，在 6.791011 秒内通过 12 项检查。补齐范围仅限这个 H6 消费对象和一个物理点，不自动推广到其他图或 grid。
4. **H13 的两种拟合顺序不是两份独立输入。** 它们使用同一组 AMFlow 样本；第三路仍共享原 ABISS 消费系数。其意义是检查装配和 ε 卷积接口。只有另一个独立图/形状因子结果才能检查所有消费系数本身。
5. **“两圈输入”不等于“两圈数值困难已解决”。** H17 是真正两圈积分，但存在 Gamma 解析答案和 AMFlow 降圈递归。既不能将它当成一般 ttbar 两圈 MI 族的验证，也不能因为发生了降圈而否认其两圈绝对值验收。
6. **H6 只剩两个 MI 并不说明漏掉了 triangle。** 实际目标含 `I[0,1,1,1]`；其在壳规则为 `C=[2(d−3)B−(d−2)T/m²]/[(d−4)(4m²−s)]`。H27 以独立参数积分验证了这一条真实规则，worker用时6.99894秒。`1/(d−4)`使有限C依赖T/B的ε¹项：测试点的灵敏度恰为`{1/5,−1/5}`。这补上了单条规则层的独立验收，不把H6原本的全部接口闭合检查升级为所有IBP均已证明。
7. **非零 D6/D8 MI 数值缺口已由 H30 补上一层。** 高维边界在 shifted ε 节点重新计算，不是把 D4 数值改名；原式矩阵中的 ε 也用同一内部变量，最终围绕目标δ=0拟合。该非零MI检查与H6/H15的零高维图通道是不同对象，不能用来宣称已验证高维图系数或非平凡高维Ward恒等式。

## 精度措辞和 D4/D6/D8

数值判据使用 `Abs[got-reference]/Max[1,Abs[reference]]`，因此参考很小时是绝对误差判据。
`WorkingPre=154`、观察到约 `1e-102` 的差值、或同一路径往返的很小残差，都不等于
103 位物理精度已获保证。应报告固定验收阈值：本轮典型为 finite-ε 的 `1e-40`
和已指定 Laurent 阶的 `1e-20`。最终振幅的 10–15 位目标还需在实际振幅组合后
测量消去损失，并以独立结果确认。

本轮 ABISS 维数通道的 **D4、D6、D8 分别是积分维数**
`4-2ε`、`6-2ε`、`8-2ε`。它们来自维数分解／维数平移的积分通道，
**不是 EFT 的 dimension-six、dimension-eight 算符阶数**。H6/H15 的高维通道为零，
因此这些小实验不验证非零高维 remnant 的符号、额外质量维数或最终组合。
H30另外验证了非零D6/D8一圈MI的绝对值与输运，但尚未接入实际非零remnant图系数。

## 下一项最值得验证的 ttbar 科学关卡

H23 已补齐这一小接口缺口，接下来优先做 **一圈 photon–top 的完整 UV 重整化
vector form factors F1、F2**，而非继续把裸单图接口的通过数量当成完整物理进度。
固定稳定、在壳 top 和明确的场／质量、耦合及积分归一化约定；加入所需的
on-shell 场重整化贡献，避免将顶点 CT 与 LSZ 因子重复计数。先用一个 Euclidean 点
和 `s/m²=5` 的真实物理支路比较，再扩到另一个物理点。

可采用独立公开的解析基准：Bernreuther 等的
[重夸克 vector form factors](https://arxiv.org/pdf/hep-ph/0406046)，
第 4 节及式 (27)、(30)、第 5.1 节给出一圈重整化处理与结果，第 6 节给出阈值以上延拓。
该文明确一圈 UV 重整化所需的 Z2,OS 项只影响 F1，F2 在该阶 UV/IR 有限。
接入前必须匹配其 ε、C(ε)、αs 展开和相位约定；不可直接比较未经换算的系数。

建议此关卡的验收输出为：两种 form factor 的独立复数系数比较、UV CT 记账、
允许保留的 IR 极点及其解析预期、物理支路标记、所需 MI ε 深度，以及将这些 form factors
重新装回 photon 通道振幅后的干涉比较。UV 重整化通过不要求全部 `1/ε` 消失；
纯虚修正仍可含 IR 极点。再往后才扩展 Z/轴流、复质量及目标混合 QCD–EW 两圈图集。

当前不存在的验收层是：完整重整化 `e- e+ -> ttbar` 振幅、完整 EW Ward/ST 集合、
混合两圈 counterterm/subdivergence 记账、实际非零 D6/D8 图系数消费闭合（H30仅覆盖MI数值层）、以及物理截面的
IR 安全组合。上述每一层均需自己的具体物理对象和判据，不能由现有 `passed` 自动继承。
