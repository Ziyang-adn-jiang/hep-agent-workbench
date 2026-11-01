# 团队实际计算链路与 agent 后端建议

日期：2026-11-01。范围：只读调查，不改科研代码，不启动 Mathematica、Kira、AMFlow，不改前端或服务。本文件是新增的本地调查记录。

本调查补充并纠正此前 `WORKFLOW_AUDIT_zh.md` 的适用范围：人工构造的 ABISS 输入实验只能说明那个输入的行为，不能据此描述团队生产流程。`HepMasslessIncomingElectrons` 是 agent 工程后来添加的函数，不是本次查到的团队原生实现。

## 1. 结论与调查边界

团队主干是原生 ABISS 的图–Born 干涉路线。不同工作人员按物理贡献分别生成图、处理维数余项、约化、求主积分，再将系数、主积分数值和反项交给组装程序。单个目录不一定包含所有阶段，历史产物可以跨人、跨目录交接。

目前 agent 的 bbbar v4 则主要是 FeynArts → FormCalc 的固定点螺旋度分支，加上已有主积分、解析关系和少量新 Kira 约化。它与团队 ABISS 干涉主线是不同路线，不能在前端混称。

已追踪：gZ/gW triangle 原生链、factorizable 的电子环拆分、WWg 局部规则加载、AMFlow 边界 runner、各贡献的 UV/IR 组装，以及当前 agent 代码。没有穷尽两位工作人员的所有目录，也没有重新验证历史数值、全部 Ward 恒等式、所有边界覆盖或最终总和。

## 2. 目录在计算中的角色

以下为服务器绝对路径；行号对应本次读取版本。

| 目录 | 已确认用途 |
|---|---|
| `/mnt/WG1/j.fagnoni/2L_Tran_g_Z` | gZ 两圈 triangle 部门的原生 ABISS 脚本、Kira 输入及回收规则 |
| `/mnt/WG1/j.fagnoni/2L_Tran_g_Z_from_home` | 另一图选择版本的生成/干涉/维数余项/Kira 输入与日志；不是上述目录的同内容别名 |
| `/mnt/WG1/jiangzhu/2L_Tran_g_W`、`2L_Tran_g_Z` | 对应 triangle 部门，含生成、约化、系数及数值装配脚本 |
| `/mnt/WG1/jiangzhu/2L_Tran_g_W_AMFlow`、`AMFlow_run/2L_Tran_g_Z` | 独立主积分边界计算；不同维数、卡和 runner 分开保存 |
| `/mnt/WG1/jiangzhu/WWg_together` | BOX 系数构造、按族加载规则、数值质量代入和系数整理 |
| `/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NLO`、`NNLO` | 按 se、vtx、box、factorizable 组织的振幅/干涉贡献及组装 |
| `/mnt/WG1/j.fagnoni/AMFlow` | 多个贡献和参考点的 MI 数值交接文件 |
| `/mnt/WG1/j.fagnoni/OS_CT_reps` | 组装程序读取的一圈、两圈 BFM 重整化常数 |
| `/mnt/WG1/j.fagnoni/OS_CT_directory` | 反项相关原始计算资料；本次未完整审计其生成链 |

用户所指目录实际为 `2L_Tran_g_Z`，未带末尾 K。

## 3. 电子质量的真实处理

### 3.1 一般 gZ/gW 子贡献

`/mnt/WG1/j.fagnoni/2L_Tran_g_Z/input/kinematics.m:13–14`：

```wl
SP[p1, p1] -> 0,
SP[p2, p2] -> 0
```

同工程 `00_generate_amplitudes.wl:9,41`，以及 `10_ampsquare_export.wl` 的主/子 kernel 初始化，同时采用：

```wl
zeroMass = {mu -> 0, md -> 0, mc -> 0, ms -> 0, me -> 0};
SetZeroMassParticles[zeroMass];
```

原 ABISS `/home/ziyanghuang/ABISS/Abiss-main/Abiss.m:355` 保存 `zeroMassSub`；`:1102,1110–1111` 在 `AmpSquare` 内将 `ME` 转成 `me`，随后对两振幅应用零质量规则。因此保存的 FeynArts 振幅仍可以含 `DiracSpinor[...,ME]`，在后续干涉阶段才完成这一处理。`from_home/feynArts_amplitudes/BornAmplitudes.m:2,6,15,19` 确实如此。

应描述为“运动学约束＋原生零质量设置＋图选择”的组合。只展示 SP 规则不完整；另外插入外旋量 helper 也不代表团队既有流程。

### 3.2 保留闭合电子环：实际采用了分组

基目录：

`/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NNLO/factorizable/se1L+vtx1L_vtx1L/VV+eeV_bbg`

| 部门 | 原始代码 | 已有产物证据 |
|---|---|---|
| `VVnoeL+eeV_bbg` | `00_generate_amplitudes.wl:9` 设 `me->0`；`:27` 使用第一代外部带电轻子；`:37` 用明确的场位置条件排除相应闭合电子环 | `BornAmplitudes.m` 外旋量含 ME；抽查 `Contribution_1_1.m` 无 me/mm |
| `VVeL_bbg` | 同名脚本 `:9` 设 `mm->0` 而保留 me；`:13,27` 外部使用 `F[2,{2}]`；`:36` 选入内部 `F[2,{1}]`；`:19` 排除外部那一代的标量耦合 | 保存的外旋量带 MM；闭合迹中电子传播子带 ME；`Contribution_1_1.m` 保留 `KiraPropagator[q2,me]` 等项及 me 依赖，已无 mm |

这套特定部门利用轻子代数标签分开外部质量与内部电子质量：原生 ABISS 把外部那一代设为无质量，同时保留内部电子环。不是按 `MatrixTrace` 动态决定整图质量，也不是调用 agent 新函数。

日志 `VVeL_bbg/logs/00_generate_amplitudes_20260609_191035.log:87,95` 记录 4 个插入和 4 个两圈振幅；现有保存振幅、干涉产物与上述设置吻合。其 `10_ampsquare_export.wl:31` 的 SetProcess 标签仍写第一代，而读取的已保存振幅是第二代标签；这是应明确记录并在复用前核对的配置差异，本次没有据此断言数值错误。

下游合并确实存在：

`/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NNLO/factorizable/full_result/VV+eeV_bbg_s_6561_t_minus_956_together_300_100/pole_test_3.wl`

- 第 7、10 行分别收集两部门及相应反项的 MI；
- 第 35、38、41、44 行拼接对应系数与主积分；
- 第 47、50 行加入相应反项贡献；
- 同目录保存 `UVfinite.m`、`IRsub2L.m`、`IRsub1L1L.m`、`UVIRfinite.m`。

这是已找到的生产实现，不应未经核对推广成所有过程通用的“替换外部轻子种类”算法。

## 4. 原生主链：每一段输入、操作、输出

以下主要依据 `/mnt/WG1/j.fagnoni/2L_Tran_g_Z` 的原始脚本，另注明其他分支。

| 阶段 | 输入与真实操作 | 输出 / 交接对象 |
|---|---|---|
| 贡献定义 | 过程、定制 BFM 模型、拓扑/粒子选择、zeroMass、`input/kinematics.m`、积分族定义 | 一个明确的物理贡献工程，不是整个过程所有图的默认集合 |
| `00_generate_amplitudes.wl` | `CreateTopologies` → `InsertFields` → `CreateFeynAmp` → `ExtractAmplitude` | `BornAmplitudes.m` 与 loop 振幅列表；这里名字 `OneLoopAmplitudes.m` 实际保存两圈图 |
| `10_ampsquare_export.wl:65–69` | `AmpSquare[amp1[[i]],amp2[[j]],MeanOverInitialState->True,ColourAlgebra->True]` | `interferences/dim4/Contribution_i_j.m`；有序图–Born 干涉，不是逐螺旋度振幅 |
| `20_compute_dimct.wl:54` | `ComputeDimRemAndSave[i,j]` | D4/D6/D8 的维数移位积分贡献；这不是 UV 重整化反项 |
| `30_shift_save.wl:47,54` | `CompleteIntegralFamilies[]`、`ShiftAndSave[i,j]` | 统一传播子动量路由和积分族表示 |
| `40_kira_input_collect.wl:103,239` | `GenerateAndSaveKiraInput`、收集 `userIntegral`、`GenerateKiraRun[ExplicitMasses->True]` | 各族的积分请求、`jobs.yaml`、`export.yaml`、运动学与传播子配置 |
| Kira | reduction / export；部分分支还有 masters 的再次约化与跨人规则回收 | 从原积分到最终主积分的规则闭包 |
| `50_generate_AMFlow.wl:27–32,58–60` | 导入积分/规则，`DetermineMasterIntegrals`，`SaveResult[i,j]` | `Coefficients_i_j.m` 和有序 `Masters.m` |
| `50_generate_AMFlow.wl:70–84` | 分维数 `GenerateMastersFolder` | 各族 `param_card.m` 与边界计算任务；此例 `Equations->False`、Grid 为空 |
| AMFlow 原始边界求解 | 真实 card ＋维数 runner；`SolveIntegrals`，必要时内部调用 Kira | 指定点 MI Laurent 展开；按 card 的每圈 prefactor/scaling 转换后保存 |
| 数值装配 | 有序系数、同顺序 MI、质量、耦合、运动学、维数与 ε 展开 | 逐图表或该部门的总贡献 |
| UV / IR 组装 | 裸贡献＋反项＋低阶结果＋该部门的 IR 算子 | 重整化结果、IR 减除项及有限余项 |

原生干涉可示意为

\[
W_{ij}=\frac14\sum_{\rm spins}\mathcal M_i^{(L)}\mathcal M_j^{(0)*},
\]

颜色处理、是否再乘 \(2\operatorname{Re}\) 或 \(N_c\)，必须由最终消费者的约定确定；`ColourAlgebra->True` 本身不能回答全部归一化问题。

实际 BOX 消费脚本将维数贡献组合为

\[
W=\sum_a C_a^{[4]} I_a^{(4-2\epsilon)}
 +\mu^2\sum_a C_a^{[6]} I_a^{(6-2\epsilon)}
 +\mu^4\sum_a C_a^{[8]} I_a^{(8-2\epsilon)}.
\]

这里展示的是所读消费者的 μ 因子约定，不能另行叠加到已经包含这些因子的文件上。依据下述 `box/AAg+ZAg/evaluation.wl:39–57`。

已有运行证据：`2L_Tran_g_Z_from_home` 的日志记录 49 个两圈振幅、2 个 Born、D4/D6/D8 各 98 个贡献，共 294 文件、1277 个积分、6 个积分族。但 `master.log:7–8` 只运行 00–40，该备份缺少后续 Kira results/AMFlow 产物。不能把阶段成功读作整个计算完成。

## 5. 多人交接的核心不是目录名

### Kira 规则

`2L_Tran_g_Z/collect_rules_ZJ.m:10–26` 从另一工作人员旧 home 路径收集 `rules_myintegrals_all_reduced_by_masters.m`。当前保存的总规则 `kira_myintegrals_1.m` 约 134 MB。各族还保留 raw rules、masters rules 和闭包后的 rules。这是实际跨人交接的一部分。

`/mnt/WG1/jiangzhu/WWg_together/50_generate_coefficient.wl:82–124` 按贡献中的 `{topology,masses}` 只加载需要的规则，`:128–133` 复用既有 Masters 顺序，`:241–263` 并行 SaveResult。应复用这种按族工作方式，避免每个任务都读巨型规则总表。

### AMFlow 边界

代表卡：

`/mnt/WG1/jiangzhu/2L_Tran_g_W_AMFlow/masters/BOX$C3$9273_mb_mt_mw/param_card.m`

- 第 1–7 行定义族、圈动量、有序传播子、运动学与有序质量。
- 第 31 行 ε 到 +6；第 51 行精度 200、线程 20；第 52 行每圈 prefactor 为 `(-I)/Pi^(dim/2)`。
- 同目录有 `BOX$C3$9273_mb_mw_mt`：相同拓扑号、不同质量排列。
- dim6 的 card 是 ε 到 +2、线程 15；`masters_dim6/AMFlow_run_chunked.m:65` 指定 `D0->6`，`:131` 使用 `dim->6-2ε`。
- 原始生成脚本、转换脚本、最终卡的精度/线程可能不同；必须以实际运行的 card 和 runner 共同确定设置。

边界输出是 `Topology[indices][point] == LaurentSeries` 等式列表。`/mnt/WG1/jiangzhu/2L_Tran_g_W/60_generate_numerical_diagram.wl:35–86` 将它转换回 userIntegral 替换表，再按有序系数与 Masters 相乘。

最少需要明确记录：传播子及其顺序、质量及其顺序、积分指标、维数、精确运动学点、每圈归一化/scaling、ε 范围、主积分顺序。拓扑号或文件名不够识别数值。

原 AMFlow `SolveIntegrals` 边界计算与我们近期使用的 C++ 微分方程输运是两类任务。后者接收已知边界与微分方程，做有限 ε 采样及 spine/ribs 扫点；不能把原项目 `Equations->False` 的边界目录说成已经完成该输运。

## 6. 最终物理装配比软件调用多一层

已读的集中式消费者目录：

`/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NNLO/eebb_numerical_results/s_6561_t_minus_956`

- `box/AAg+ZAg/evaluation.wl:7–13` 同时读取两圈与一圈/反项 MI；`:28` 读取一圈 CT 库；`:96–108` 明确构造 IR 算子及其低阶乘积。
- `vtx/bbgV+S/evaluation.wl:25–30` 读取一圈、两圈 CT，并定义电荷与弱混合角反项关系；`:111` 将这些项与裸贡献装配。
- `se/VV/evaluation.wl:25–30,54–68` 同样区分裸两圈、1L×CT、2L CT。
- `factorizable/VV+eeV_bbg/evaluation.wl:7–10,35–65` 合并有/无电子环部门及对应反项。
- `full_result/eps_power_coeffs.wl:7–15` 相加各部门并逐阶读取 ε⁻³、ε⁻²、ε⁻¹、ε⁰。

该集中目录本次只确认了消费脚本，未发现这些目录下直接保存的目标 `.m` 输出；不能将它当成全部已执行完成的证据。上文 factorizable 独立 `full_result/.../pole_test_3.wl` 旁有实际保存输出，且明确从团队 AMFlow 目录取数。

此集中脚本的 WWg D8 读取与组合被注释，最终读取 `UVfinite_no_dim8.m`。这是这个历史消费者的范围，不代表后来 BOX D8 表不存在，也不代表本次已查到新表回灌这个旧消费者的完整链。

IR 方案也必须保留原式。例如 factorizable `evaluation.wl:92–103` 的 IRQED 包含 ζ(2)，另定义删除该项的 tildeIRQED，按不同低阶乘积使用。不能把所有脚本自动改写成统一“删除 Laurent 极点”后还声称有限项定义不变。

本次没有重新计算 pole residual。`box_gamma5_ambiguity_test/eps_power_coeffs-15.0.nb` 是已算 Laurent 结果的逐阶比较，不能据目录名声称做过 γ5 转换，也不能把 pole comparison 当作 Ward 恒等式。完整 Ward 公式、对应 Green 函数/反项和原始检查程序仍需单独对接。

## 7. 当前 agent 与生产链的差距

以下路径相对本地 `agent_build_v0_20261030/`。

| 当前实现 | 已核对的事实 | 建议定位 |
|---|---|---|
| `fixtures/common/eeff_inputs.wl:17` | 新增外旋量 helper | agent 实验适配，不是生产默认机制 |
| `fixtures/bbbar_selfenergy/generate_project.wls:27–48` | 排除全局 me 零质量，再调用新 helper | 需与对应原生贡献配方核对，不能宣称已复刻团队做法 |
| `fixtures/bbbar_ew_scalar/probe.wls:17–37` | FeynArts + MatrixTrace 分支 + FormCalc | 独立的固定点螺旋度计算路线 |
| `fixtures/bbbar_ew_scalar/numeric.wls:34–70` | 固定点/质量，原 MI→PV 归一化转换，解析与规则补齐 | 保留为已有 benchmark，不冒充通用原生接口 |
| `scripts/bbbar_ew_scalar_ibp.py:24–31` | 手列四个重新约化的 Kira 家族 | 未来从 ABISS 原生 family/请求接入 |
| `src/hep_agent/intent_planner.py:43` | 只选几个固定配方；未实现任意过程编译 | 应逐个接入真实贡献工程，而非放宽名字便声称支持 |
| `src/hep_agent/runner.py:33–68`、`workflow.py:99–123` | job、CPU、重连、依赖、审阅 | 可以继续复用 |
| `src/hep_agent/research.py:117–138` | 研究工具目前以读运行、读文件、写笔记为主 | 模型接入不等于已具备任意科研执行能力 |

## 8. 后端应如何写：少量通用编排，复用原生科研阶段

推荐五个职责清楚的部件，不另造物理代数系统：

1. **贡献配方。** 保存物理过程、所算贡献、原始模型/选择、质量近似、投影/自旋约定、维数与需要的 CT/低阶输入。共享项目参数，但允许明确的部门差异。
2. **ABISS 工程适配器。** 在自有运行目录准备 `input/` 和原生阶段调用；运行 00→10→20→30→40→SaveResult。Python 只组织输入、命令、依赖和产物位置，不另加隐含质量/γ5处理。
3. **Kira 适配器。** 承接真实积分族与积分请求，调用 reduction/export，纳入跨族/masters 约化，返回原生规则。复用已完成规则或只跑缺失族。
4. **MI 服务。** 区分“读取已有同点结果”“AMFlow 求新边界”“微分方程输运到新点”。各方式返回同一物理定义的 MI 替换表，明确实际 card、runner、维数与归一化。
5. **物理组装器。** 配对系数与 MI，加入该部门 CT 和低阶结果，调用原有 UV/IR 消费逻辑；Ward、UV、IR 分开登记证据。

LangGraph 继续负责上述任务的依赖、运行、等待、失败续算和人审。模型负责提出/选择配方、解释证据、定位问题；修改质量近似、图覆盖、γ5或 IR 定义应作为显式物理方案，而非隐藏在异常恢复里。

无需为每个已有计算统一重写巨型表达式或反复 Together。`WWg_together/combine_together_coeffs_dimx.wl:344–345` 的逐系数 Together 是振幅系数整理，不是 AMFlow 求解器的强制输入条件。

### 最小落地次序（建议，本轮未实施）

1. 先建立一份原生 gZ 部门配方，把 00–50 与实际规则、card、产物完整对应；区分两个 gZ 版本，不能拼接不同图集。
2. 接入 factorizable 的两种电子环部门，验证质量分组与最终消费者吻合；不加入新 helper。
3. 接入一个 W/BOX 部门，验证有序质量、不同维数与规则局部加载。
4. 接通原始反项/低阶结果/IR 组装，建立科学检查入口；再推广全一圈或 ttbar。
5. 前端每节按“物理选择与公式 → 关键原生代码 → 实际产物/验证”呈现。只展示该次实际执行的路线；完整源代码和运行日志点击展开。

不需要推翻已有执行器；需要替换的是把几个 agent 固定算例误当成团队统一生产流程的那层假设。

## 9. 已遇到的工程问题与尚缺的证据

- 多个原始脚本仍含 Mac/旧 home 路径。日志里出现 `Import::nffil` 后仍保存产物并报告成功；需核对缺失输入实际是否被使用，不能单凭退出码判断。
- `OneLoopAmplitudes.m` 可保存两圈图，W 表可沿用 gz 文件名，`dimct` 不是 UV CT；后端必须依据实际输入定义解释任务。
- 个别拓扑用序号选择，需保留对应模型/软件与真实图集，而不是只复制数字。
- 同一拓扑不同有序质量、不同 card/runner、不同参考点不能合并成一个任务身份。
- 原生干涉、L/R 投影、form-factor 投影、FormCalc 螺旋度是不同输出对象；不能只用“振幅”三个字掩盖区别。
- `SetPrecision`、输出文件名中的 300/100、程序结束均不能单独证明实际有效数字。
- 尚未完整追溯所有反项的上游生成、所有贡献的 Ward 实现、全色求和约定和最新 BOX 表到完整振幅消费者的最后交接。本报告不宣称这些已经验收。

本轮所有服务器操作均为目录/文件读取；未修改任何原始或 agent 代码，也未重启前端或任务。
