# 团队 AMFlow／微分方程数值接口只读审计

日期：2026-11-01。范围为两位工作人员的实际卡片、启动器、执行日志、边界文件与替换表；未执行 Mathematica、Kira、AMFlow 或输运计算，未修改任何服务器文件。本文和两个 JSON 证据文件是本轮新增的本地调查资料。

## 结论

可以复用的原生接口已经存在：ABISS 生成的 `param_card.m`、AMFlow `SolveIntegrals`、边界等式列表、`userIntegral` 替换表，以及 LiteRed/Kira 导出的含 `d` 微分方程。需要工程化的是这些接口之间的交接，而不是重写它们的物理内容。

历史边界数值与后来的 C++ 输运必须分开描述。抽查的真实 AMFlow 日志打印版本 **1.1**；现装 2.0 才提供默认 C++ 求解器。不能用当前目录里的新版启动器选项，倒推数月前日志对应的运行配置。

## 原生数值链路

1. `GenerateMastersFolder` 接收质量、边界点、精度和线程设置，按维数输出 `masters/`、`masters_dim6/`、`masters_dim8/`。例如 JiangZhu `2L_Tran_g_Z_different_kinematic_point/50_generate_AMFlow.wl:70–84`。该脚本声明 30 位、90 线程；本轮抽到的最终卡片并非全部保留这组参数，必须读取实际 card。
2. 启动器把 card 中的传播子动量和质量转换成 `p_i^2-m_i^2`，设置 `AMFlowInfo["Loop"/"Leg"/"Conservation"/"Replacement"/"Numeric"]`，并把原始主积分转为 `j[MyTopology,indices...]`。
3. 维数不仅藏在目录名中：D6 runner 显式调用 `SetAMFOptions["D0"->6]`，并在输出阶段采用 `dim->6-2 ε`。D8 同理。card 没有独立的 D0 字段。因此接管现有作业必须同时读取 card、runner、实际日志。
4. `SolveIntegrals[integrals,precision,epsorder]` 中 `epsorder=2 L+EpsilonOrder`。输出再展开到 card 的 `EpsilonOrder`。这里两个 order 的语义不能混淆。
5. BC 输出采用

   \[
   B_i(x_0,\epsilon)=\left.\frac{I_i^{\mathrm{AMF}}(x_0,\epsilon)}{P(D)^L\,S_i}\right|_{D=D_0-2\epsilon},\qquad
   P(D)=\frac{-i}{\pi^{D/2}}.
   \]

   `P` 为 `PrefactorPerLoop`，`S_i` 为 `Scaling[[i]]`。实际 D6 原始 runner 的相关行是 `.../2L_Tran_g_W_AMFlow/masters_dim6/BOX$C2$406_mb_mw/BC/AMFlow_run.m:56–68`。不要把这些边界直接当作另一种积分测度的数值。
6. `collect_bcs.m` 将 part 文件合并成等式列表；`MIs_rep_dim6.wl` 再将 `BOX$...[indices][s0,t0]==value` 转成 `userIntegral[family,{mass labels},indices]->value`。后一转换**消去了点信息**，输出头也没有维数。维数和点依赖所属目录及调用者维持。
7. 老 SeaSyde 模板读取 `PathEquations`、BC、ordered masters、`Variables` 和质量，调用 `SetSystemOfDifferentialEquation` / `TransportBoundaryConditions`，结果乘回 `Scaling`。抽查 card 的 `Grid` 均为空，所以存在 SeaSyde 模板不等于曾执行网格扫描。

## 真实运行证据与静态覆盖

`native_numerics_evidence.json` 保存 14 个小样本 card 的字段、主积分顺序、part/merged BC 的键覆盖，22 个源文件／日志的逐行快照及两份 LiteRed notebook 的相关片段。覆盖检测只是语法层检查，不能证明数值精度。

| 样本 | 维数 | 边界与积分覆盖 | 实际参数 |
|---|---|---|---|
| Fagnoni AAg+ZAg，A1_134 | 4、6、8 | 每维 31 个主积分；31 个 part 和 merged BC 均存在，主积分顺序与 card 一致，无重复 | `(s,t)=(6561,-956)`，70 位，输出 ε 到 +4 |
| JiangZhu gW，C2_406 | 4 | 6 个 part 与 merged BC，顺序一致 | 精确 `Re(mz²)` 点，200 位，ε 到 +6 |
| 同一 gW 样本 | 6、8 | 6 个 part 各自覆盖完整，未见该位置的 merged BC | 同一精确点，200 位，ε 到 +2 |
| JiangZhu different-kinematics gA，C1_37 | 4、6、8 | 每维 2 个 part，覆盖完整，未见该位置 merged BC | `(87362/625,-43681/2500)`，70 位；D4 到 +6，D6/8 到 +2 |
| Fagnoni extra gZ，C2_994 | 4、6 | 每维 23 个 part 和 merged BC，顺序一致 | 第二精确点 `s=87362/5`；D6 到 +2 |

两份明确完成的执行日志：

- `/mnt/WG1/jiangzhu/AMFlow_run/2L_Tran_g_Z/masters/BOX$C2$406_mb_mz/BC/log.master001.out`：10 行版本 1.1；47 行选第一个 master；164–165 行记录 SolveIntegrals 完成 325 秒并写出 part。日志路径仍为旧 `/home/jiangzhu/...`，说明归档经过搬运。
- `/mnt/WG1/j.fagnoni/AMFlow/NNLO/box/box2L/AAg+ZAg/s_6561_t_minus_956/masters_dim8/BOX$A1$134_mb/BC/log.master001.out`：14 行版本 1.1，51 行设置 D0=8，79 行给出原点和复质量，155–156 行记录完成 113 秒并写出 part。

不能把日志的 `finished` 当作独立精度验证；这里只用它证明调用实际发生并产生了相应产物。

## 确认的交接缺口

### 1. 目录中的不同维度未必是同一个点

`/mnt/WG1/jiangzhu/2L_Tran_g_Z_different_kinematic_point/masters/BOX$C2$406_mb_mz/param_card.m` 与其 BC 是 `(87362/625,-43681/2500)`。

同一工程下 D6、D8 card 却仍是

\[
s=\frac{17512662486387803263671712160645837683598540}{2107683910061250124171689223333157777841},\quad
t=-\frac{21798762367109368612915696643842881439604302279}{5269209775153125310429223058332894444602500},
\]

且此次没有看到它们的 BC/part。这说明该归档不能不加检查地视为三维数的完整同点数据集；不意味着其他已发布目录的结果错误。

此外该目录的 `60_generate_numerical.wl:16–19` 使用 `Re[mz^2]` 点，而 `50_generate_AMFlow.wl:63–65` 使用 `8 mb²` 点。两脚本不能原样串起来。实际 BC 点应在装配前与系数求值点匹配。

### 2. 替换表的 LHS 无点、无维数，跨表 Join 会悄悄碰撞

`mi_identity_collision_audit.json` 静态检查了 15 个真实 `MIs_rep.m`：每份自身没有重复 LHS；跨文件有 21 组 LHS 集合相交。相交本身可以是合法复用，但不能默认 first match 正确。

最小跨点负例仅含两个主积分：

- 原点表：`/mnt/WG1/j.fagnoni/AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVeL_bb1LCT/s_6561_t_minus_956/masters_dim6/MIs_rep.m`。
- 第二点表：`/mnt/WG1/j.fagnoni/AMFlow_extra/VVeL_bb1LCT_s_1000mbsq_theta_pi_over_4/masters_dim6/MIs_rep.m`。

两份都有 `userIntegral[box$A1$6,{me},0,1,0,0]` 和 `userIntegral[box$A1$6,{me},0,1,1,0]`。原点为 `(6561,-956)`、ε 到 +4；第二点为

\[
s=87362/5,\qquad t=-\frac{165114656070177455065034459478166421316040754037210286}{64657825211755908094769742145900992773641099128275},
\]

ε 到 +2。上述点不只是目录名，而是 card 和实际 BC 的点。测试应选择依赖 s 的泡积分 `[...,0,1,1,0]`；tadpole 可不依赖 s，不能以它数值不变认定点校验无必要。

同一原点的 `masters/` 与 `masters_dim6/` 也有完全相同的 LHS，可作为跨维数负例。

合法复用正例：原点 `VVnoeL+eeV_bb1LCT` 与 `se/se1L1LCT/VV1L1LCT` 的同维度表重合5个 MI，RHS 在去空白后逐字一致。D4、D6 分别成立；这是存储一致性，未证明独立来源。

### 3. part 跳过不等于数值内部续算

`.../2L_Tran_g_W_AMFlow/masters/run_all_topos_all_masters_bg_v4.sh`：

- 412 行仅以 part 非空判定跳过；290 行仅以返回码0标 `[OK]`。
- **236 行在每次启动 chunk 前删除该 chunk 的 cache**。因此它保留“完成 part 跳过”，没有保留未完成 chunk 的 AMFlow 内部续算。
- `cleanup_done_cache.sh:56–60` 也以 part 非空作为可删 cache 的依据。

复用并发和 part 组织即可，不应照搬“非空即完成”或启动先删缓存。检查有序目标覆盖、无未求值对象、点/维数/归一化一致后，再确认可复用的完成产物。

### 4. 现存 runner 与历史执行不完全一致

gZ 当前 `masters/AMFlow_run_chunked.m:212–213` 设置 `UseCache=True`、`SkipReduction=True`，但上述旧日志的实际选项是 False。旧 chunk runner 还只切 `Masters`、不切 `Scaling`；新 group-aware runner 179–183 行才同步切 Scaling。抽查所有 Scaling 均为1，故不能据此声称这些历史数值有误。

`SkipReduction` 是跳过 AMFlow 首次目标积分约化，前提是给定对象已是主积分基或其子集，并不是省略后续构造微分方程所需的所有 IBP。原装 `amflow-master/CHANGELOG.md:23–24` 和 `options_summary:25–27` 明确说明；需要保留这一前提。

### 5. 搬运路径与点标识不应靠字符串猜测

gW card 的输出路径仍指旧 `/home/ziyanghuang/my_kira_project/AMFLOW_parallel_test/...`。直接执行归档 runner 会按旧 card 写文件，不能只把工作目录切到 agent_build。

`MIs_rep_dim6.wl:26–43` 又从目录名拆 family/mass labels，再用新标签覆盖 BC 点。新适配器宜直接读 card 的 family、实际传播子质量、Masters、点和维数，沿用原生对象而不再增加新的命名解析。

## 微分方程不是只靠 AMFlow 模板生成

- Fagnoni 原生 `.../seasyde_equations/NNLO/se/se1L1LCT/VV1L1LCT/LiteRed.nb` 保留 `SetDim[d]`、`NewDsBasis`、`Dinv[MIs,s/t] // IBPReduce` 和导出 `SeasydeEquation.m` 的输入及历史输出。
- 该目录实际 `Masters.m` 是5个 `userIntegral`；`SeasydeEquation.m` 是对应 s/t 导数的10个方程，含符号 d。质量相同但 flavor/family 名不同必须通过显式映射连接。
- JiangZhu `.../SeaSyde_Equations_for_All/2L_Tran_g_A/BOX_A1_293_mb/LiteRed.nb` 对 MI 求 s/t 导数，将导数需要的积分导出 `myintegrals`，导入 `rules_myintegrals_all_raw.m` 与 `rules_masters_all.m`，再导出 `SeasydeEquatiom.m`。这是 LiteRed 微分加 Kira 规则闭合的另一路真实接口。
- 名为 `.../SeaSyde_Equations_for_s/2L_Tran_W_Gc/generate_equation.wl` 的脚本反而设置 `Equations->False`，且未在文件内建立完整 masters/rules；不能单凭文件名认为其可重建 DE。

原始含 d 方程可保留给后续有限 ε 的 C++ 输运；应验证主积分顺序和维数替换，在必要时投影路径变量。无需为了适配新求解器先把完整 ε Laurent 系统符号展开。

## 最小接入与验证矩阵（建议，尚未执行）

| 检查 | 精确算例与维数 | 输入／验收 |
|---|---|---|
| BC交接 | A1_134，`(6561,-956)`，D4/6/8 | 上述 AAg+ZAg card→31份part→merged→MIs_rep，逐 tuple 比较、维数与point不丢、还原归一化；现已完成键/顺序静态检查，未重新算数值 |
| 小型重新求边界 | gA C1_37，`(87362/625,-43681/2500)`，先D4再D6 | `.../AMFlow_different_kinematics/2L_Tran_g_A/masters{,_dim6}/BOX$C1$37_mb/`，两MI；比较旧AMFlow边界与新2.0，要求逐ε系数达到约定精度 |
| 内部续算 | 同一 C1_37，固定质量/点/D0与软件选项 | 中断后保留cache，重接后与完整运行比较；确认未无条件删cache，最终LHS完备 |
| 错点拒绝 | 上述2条电子MI的两个D6表 | 原点请求误接第二点表必须识别；不能只按userIntegral头取first match |
| 错维度拒绝 | 原点电子MI D4表与D6表 | 同LHS不能跨维数替代 |
| 合法重复输入 | 原点同维度VVnoeL与se1L1LCT的5条重叠 | 记录来源并确认一致后去重，不能无理由拒绝所有重复 |
| DE接口 | Fagnoni 5个一圈中性自能MI、含d原式，原点BC | 校验 ordered MI ↔ s/t方程↔BC，再选一条短路径比较直接边界；该DE的t导数为0，可先验证s输运 |

新后端应把 `BoundaryProblem` 所需信息限定为已有原生数据：有序积分、传播子、质量、精确点、D0、ε输出深度、测度/Scaling、软件和runner；再调用薄执行器。对每个消费贡献再明确所需ε阶数。既有边界求值和网格输运是两个可独立续算的阶段，避免反复为每个运动学点重做同一约化。
