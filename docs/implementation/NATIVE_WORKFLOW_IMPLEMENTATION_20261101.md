# 原生 ABISS 计算入口与一圈装配

本次将原生贡献生成和原生一圈装配接入已有执行器。服务器写入范围仍为 `/mnt/WG1/ziyanghuang/agent_build`；Jiang、Justin 的原始代码、安装的软件包和既有生产结果只读。

## 两个实际入口

**贡献生成入口**使用 ABISS 原来的图生成、`AmpSquare`、`ComputeDimRem`、动量重路由与积分表达式接口。过程、图选择、零质量规则、运动学、投影和归一化由一份 `NativeAbissSpec` 记录。当前真实样本是团队的两圈 gZ 三角贡献，不代表完整两圈振幅。

**一圈装配入口**直接使用原始 ABISS 的 bb̄ NLO 系数。它包括原有中性自能，不再依赖从 factorizable 两圈表达式提取一圈自能，也不要求重新生成 FormCalc 自能。独立 Ward 和顶点 UV 检查仍可使用既有检查支路。

这两个入口彼此独立：新生成的两圈单贡献不是一圈装配的输入。一圈入口的有限结果也不构成新生成两圈贡献的验收。

| 输入 | 产生的对象 | 本版含义 |
|---|---|---|
| 原生过程、图选择、质量规则和运动学 | FeynArts 图集与 ABISS 原始振幅 | 保留原软件接口 |
| 一张圈图与一张 Born 图、明确投影 | 原始有序干涉 | 原件不覆盖 |
| 原始干涉 | D4、D6、D8 独立文件 | 每次从 raw 重算，避免重复升维 |
| 独立维数文件、原积分族配置 | 重路由后的标量积分表达式 | 不冒充已完成 IBP |
| 标量表达式、指定规则、有序 basis | 有序系数向量和配对信息 | 独立主积分 basis 与可数值求值 basis 分开声明 |
| 原始 NLO 系数、同点 MI、已有 CT 库 | 一圈 QCD/EW 有限有序干涉 | 固定点、固定方案、保留强子输入参数 |

## 如何使用

在服务器工作目录中：

```sh
cd /mnt/WG1/ziyanghuang/agent_build
export PYTHONPATH="$PWD/src"

# 创建原生一圈计划；这一步不提交数值作业。
.venv/bin/python -m hep_agent.cli native-plan my-native-bbbar
.venv/bin/python -m hep_agent.cli start my-native-bbbar

# 查看真实审阅节点和运行状态。
.venv/bin/python -m hep_agent.cli status my-native-bbbar
```

网页的新任务页提供 **bb̄ 原生 ABISS**。该入口直接调用 `/api/native/bbbar/runs`，不依赖模型连接。自然语言规划能力表也登记了同一入口；模型只能选择已实现范围，不能将其他点改写为当前参考点。

当前点为

\[
s=6561\,\mathrm{GeV}^2,\quad t=-956\,\mathrm{GeV}^2,
\quad m_b=4.18\,\mathrm{GeV},\quad\mu=1\,\mathrm{GeV}.
\]

新点需要新的匹配输入；接口会拒绝把当前数值反项和主积分移用于其他点。

原生单贡献接口：

```sh
.venv/bin/python -m hep_agent.cli native-contribution prepare my-gz 001 --fixture team-gz
.venv/bin/python -m hep_agent.cli native-contribution run my-gz 001 --stage generate
.venv/bin/python -m hep_agent.cli native-contribution status my-gz 001 --stage generate
# 确认该阶段报告通过后，依次运行 interference、dimrem、route。
# coefficients 另需 --stage-inputs，显式给出有序basis、规则和消费者约定。
```

重复提交同一阶段会连接同一作业；改变物理输入使用新 attempt。贡献接口是显式阶段工具，不自行决定完整振幅所需的所有图与约化任务。默认 gZ 示例选择 101×2，其新干涉计算曾超过 300 秒预算；首次完整试运行宜使用已验证的 `fixtures/native_abiss/team_gz_142_1.json` 配置。101×2 仍用于历史 raw 的非零 D6 和归一化验证。

## 一圈流程与归一化

新的一圈计划有九个任务：AA 两点检查、中性两点/Goldstone 检查、光子 bb̄ 检查、Z/Goldstone bb̄ 检查、轻子 Ward 检查、QCD 顶点 UV、EW 顶点 UV、Ward 证据审阅、原生装配。执行器仍提供计划审阅和最终科学审阅。

只有振幅来源改变为直接读取原团队的 NLO 部门。Ward 检查各自的在壳或离壳范围、γ₅ 约定与未覆盖范围由对应报告给出；恒等式不由进程退出码或 IR 极点相消推断。

装配的对象是

\[
\mathcal V^{(1)}=\frac14\sum_{\mathrm{spins}}
\mathcal M^{(1)}\mathcal M^{(0)*},
\qquad\text{固定外态色，未额外乘 }2\operatorname{Re}\text{ 或 }N_c.
\]

QCD 与 EW 系数分别去除 `EL^4 GS^2` 和 `EL^6`。反项沿用当前 OS/CMS 库，\(\Delta\alpha_{\mathrm{had}}^{(5)}/\alpha\) 保留为参数；不擅自修改旧库与其他版本文件之间的符号约定。IR 有限方案保持 `minimal_poles`，采用完整 d 维 Born 的乘积再取常数项。

装配输入在创建计划时保存：**146 份文件，2,307,150 字节**，包括实际消费的系数、MI 表、耦合、CT、family card、runner 与最终 BC。来源保留在清单中；失败重试复用同一份输入。软件包本体只读引用，自有实现另存于每个 run 的 `code/`。

## 交接修复

| 原风险 | 新行为 | 真实验证 |
|---|---|---|
| 重复对已分离 D4 做升维 | 原始干涉单独保存；新阶段从原始 raw 读取 | 选定 gZ 原始贡献 |
| 同一 MI 集合顺序不同 | 系数与完整有序列表绑定；显式置换 | 两份 177 项列表，28 个位置不同 |
| 零贡献输出 `{0}[[2]]` | 零贡献输出与 basis 等长的零向量 | 177 个零槽与原错误文件负例 |
| 部分规则当作完整结果 | 明确核对所需 LHS，零规则也必须保留 | 缺项拒接 |
| 同名 MI 跨点或跨维混用 | 核对点、D0、传播子/质量顺序、测度、scaling、ε范围 | 实际跨点与 D4/D6 负例 |
| 只核对文件夹或 card 声明 | 核对 BC equality 的实际点和 MI 表的实际数值来源 | 50 份 BC 点、50 份 MI/BC 一致性检查 |
| 合法重复被一律拒绝 | 同身份、同系数重复可合并 | 5 个实际重叠 MI |
| 未完成或非有限产物发布 | 验证器拒绝未求值表达式和非有限数，保留 pending cache | `{0}[[2]]` 和两处 `ComplexInfinity` |

`publish_native_part` 已用真实失败样本验证，但尚未接管旧 AMFlow 的批量 part 生产程序。原生装配只消费核对通过的既有边界；本轮没有重跑整套 AMFlow 边界。

## 实测发现的 μ 归一化差异

旧 ABISS 版本在升维时使用

\[
(1/(\pi\mu))^L,\qquad(1/(\pi\mu)^2)^L,
\]

当前原作者安装版本使用

\[
(1/\pi)^L,\qquad(1/\pi^2)^L.
\]

同一份两圈 gZ 原始干涉的符号比较得到

\[
C_{6,\mathrm{current}}=\mu^2 C_{6,\mathrm{archive}}.
\]

D4 相同，本样本 D8 精确为零。μ＝1 的数值回归无法发现这个差异，因此不能用于证明新旧升维约定通用兼容。没有自动乘除 μ²。系数消费者须明确声明当前或历史约定，历史约定不兼容时在提交前拒绝。

## 原生阶段的实际验收

本轮重新生成 142 张 gZ 两圈图和 2 张 Born 图，所选振幅与原团队文件完全一致。新生成的 142×1 干涉通过原生 `AmpSquare` 后与原始 raw 完全一致，耗时 13.62 秒；随后分离 D4/D6/D8 用时 7.38 秒。另用 101×2 原始 raw 检查非零 D6 和 μ 约定，独立 attempt 重算得到逐字节一致的三个维数文件；重复提交原 job 不重算。

101×2 的原生重路由耗时 142.47 秒，得到 D4 的 93 个积分和 D6 的 13 个积分，合并后为 105 个有序数值求值 basis，D8 为零。系数阶段输出三个 105 维向量，有限、已求值且精确重构对应表达式。这是 **integral evaluation basis**，没有宣称本轮通过 Kira 证明了其独立性。历史消费者约定不兼容的实际请求在创建作业前被拒绝。

一次系数 attempt 在写出通过的数学报告后发生内核退出崩溃，执行器将作业标记为失败，新接口没有返回可消费的系数绑定。新 attempt 复用已验证的重路由文件后成功；同时验证数学报告和作业终态是交接条件。

## 已核实的数值结果

冻结输入的独立装配耗时 **13.94 秒**，**497 项检查通过**，其中包括独立的中性自能＋参数反项 UV 检查、完整 QCD/EW IR 极点匹配、删除自能或反项后失配的负对照，以及与旧装配的 30 项回归。旧装配共享 MI 和 CT，属于来源与代数回归，不是另一种数值积分算法。

\[
\begin{aligned}
F_{\mathrm{QCD}}&=-0.5258342034199846503
 +1.0333985403798352534\,i,\\
F_{\mathrm{EW}}&=-2.5637980867553998594
 -1.1979087180384310738\,i
 +0.29107238573884131984\,\frac{\Delta\alpha_{\mathrm{had}}^{(5)}}\alpha.
\end{aligned}
\]

这些是上述约定下的有序干涉有限系数，不是完整的逐螺旋度振幅或包容截面。现有 CT 库未独立标记每项的 UV 与 IR 极点，不能把总重整化/IR 一致性写成全部部门的逐项 UV 来源证明。

## 证据位置

- 装配完整报告：`experiments/native_assembly_20261101/attempt04/report.json`。
- 装配输入与迭代记录：`docs/implementation/assembly/native_assembly_evidence.json`。
- 交接真实样本与单测：`docs/implementation/handoff/real_handoff_evidence_20261101.json`。
- 原生贡献接口与实际阶段：`docs/implementation/native_abiss/README.md`。
- 完整九任务验收：`experiments/native_integration_20261101/integration_acceptance.json`（服务器原件位于 `runs/native-nlo-integration-20261101-a/`）。真实执行状态 **TEST_COMPLETE**，**715 项检查通过、18 次控制器重接**。全部任务绑定逻辑 CPU 103，顺序执行；原生装配任务 467 项检查，另一次单独装配额外包含 30 项旧结果回归，因此为 497 项。所有自动审阅均标记 `integration_test/test_harness`，不代替最终人工科学验收。

原生图生成仍观察到间歇性 Wolfram 内核崩溃；失败日志和独立 attempt 保留，不能仅凭一次成功宣称此问题已解决。大单贡献干涉也可能超过当前单任务预算；真实小贡献用于验证阶段交接。

完整 tt̄ CT 提供器、新过程全部贡献的自动分类，以及新生成系数到新 AMFlow 边界的通用执行链，仍需各自实现和验证。不能从本版固定点与单贡献实测外推为任意过程已可自动完成。

## 检查与界面

新入口、配置约束、真实审阅节点持久化及 HTTP 重接的针对性检查通过；最终新增模块的 39 项针对性测试通过，较早的相关回归覆盖 46 个测试（两组含重叠项）。网页新增原生入口、有限干涉表格及逐阶数据展开；资源标签显示逻辑 CPU 的编号，不再把编号 100 写成容易误读的 CPU 数量。

## 运行边界记录

原团队源文件、软件包和生产结果未修改。科学作业通过 Landlock＋seccomp 的现有执行器运行。一次早期 pytest 使用默认临时目录，误写到 `/tmp/pytest-of-ziyanghuang/pytest-0`；该自有目录及当时指向它的链接已清除，后续测试显式使用工作区内的 `runtime/`。不把这一例外描述为全程没有工作区外写入。其他人的临时文件与任务未触碰。

前端构建通过，并在独立浏览器中检查了原生入口和真实有限结果显示；证据为 `experiments/native_integration_20261101/browser_acceptance.json` 与同目录截图。
