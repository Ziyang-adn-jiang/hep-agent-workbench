# H32：定位小段输运的隐藏线程开销

服务器证据路径均相对于 `/mnt/WG1/ziyanghuang/agent_build`。本实验只读既有 H8/H14 结果，新增测量产物写在 `experiments/20261030_3h/`；两组测量期间没有修改原安装、原输出或生产默认。

## 先看已有阶段计时

下表是 probe 自身的 wall time，略小于外层 JobRunner 用时。C++ 列合计所有独立 `desolver` 调用；prepare/check 是各一次 Wolfram 调用。

| ε样本 / 工作位数 / 阶数 | 总耗时 | C++合计 | prepare | check |
|---|---:|---:|---:|---:|
| 12 / 154 / 308 | 57.563s | 43.934s | 6.895s | 6.657s |
| 12 / 80 / 160 | 56.638s | 43.593s | 6.286s | 6.681s |
| 9 / 154 / 308 | 45.208s | 32.793s | 6.608s | 5.749s |
| 9 / 80 / 160 | 45.224s | 32.701s | 6.718s | 5.748s |
| 8 / 80 / 160 | 41.333s | 29.005s | 6.865s | 5.411s |
| 6 / 80 / 160 | 33.039s | 21.804s | 6.471s | 4.724s，验收失败 |

六样本的失败 checker 记录保存在 `work/check_grid.execution.json`，因调用抛错而没有追加到顶层 `executions`；上表已纳入该实际记录，不能把这4.724秒误归为调度开销。

H8 的108次调用中，C++内部 `total` timer 合计43.714秒，而 `regular_run` timer 合计仅0.2377秒。外部调用计时与内部总计仅差0.220秒。降低到80位／160阶后，推进核心确实降至0.1031秒，但总调用仍为43.593秒。这说明主要时间在 C++内部、推进核心以外，不能直接称为启动主进程的开销。

官方 `ScopedTimer` 使用 `high_resolution_clock`，测的是墙钟时间。因此继续测量真实 CPU 时间与上下文切换，而没有据上述日志猜测 CPU／I/O瓶颈。

## 固定小段的对照实验

输入来自 `runs/bubble_grid_20261030_a/grid/work/eps_001/m1_s1`：`mu: 1 → 6/5`、`s=-1`、`eps=101/31622700`。保持 WorkingPre154、XOrder308、ExtraXOrder50、RationalizePre100、RunLength1000、NThread1。

每种设置各8次，每次独立输出目录；原边界、DE与参考解只读。外层 JobRunner 绑定CPU100、60秒预算。用 `perf_counter` 记录子进程 wall time，以 `RUSAGE_CHILDREN` 差分记录回收后的子进程及其子代 CPU与资源计数，并读取原程序内部 timer。首个样本保留但不称为冷缓存；未清理系统缓存。

第二组只给该 JobRunner 增加 `env={"MPS_JOBS":"1"}`，没有改变方程、数值设置或软件。两组共16份 solution **全部与 H8 原解逐字一致**。

| 指标，试次2–8中位数 | 原环境 | `MPS_JOBS=1` |
|---|---:|---:|
| 单段 wall | 0.725000s | 0.009275s |
| 子进程及子代 CPU | 0.716644s | 0.009020s |
| user CPU | 0.085434s | 0.004176s |
| system CPU | 0.634140s | 0.004838s |
| C++内部 total | 0.722967s | 0.007686s |
| `regular_run`核心 | 0.002067s | 0.002078s |
| voluntary context switches | 197794 | 22 |
| involuntary context switches | 1629 | 11 |
| 输入块I/O计数 | 0 | 0 |

各行独立取中位数，因此 user 与 system 的中位数之和不必等于 CPU总计中位数。单段 wall 中位数改善为 **78.17倍**；外层八次测量 job 用时由6.023秒降到0.267秒。核心推进耗时基本不变，大量 system CPU与切换消失。

## 源码定位与接口边界

当前 AMFlow 安装的 `diffeq_solver` 下：

- `src/apps.cpp:53` 读取 `NThread`，默认1；原 YAML 与日志也明确为1。该值用于 AMFlow 批量ε分支，不会自动约束嵌套 MPSolve。
- `src/apps.cpp:423` 在 `RegularRun` 中调用 `get_poles`；`src/diffeq.cpp:320` 调用 `call_mps_mpsolve`。
- `include/polyrat.hpp:393–398` 另启 MPSolve，只传求根目标及精度参数，没有传线程数。
- 已安装的 MPSolve 二进制包含 `-j n` 的线程帮助及 `MPS_JOBS` 环境变量说明。上游实现优先读取 `MPS_JOBS`，否则查询在线逻辑处理器数量，并据此建立线程池；这与单CPU affinity约束并不是同一个设置。[MPSolve 官方线程实现](https://raw.githubusercontent.com/robol/MPSolve/master/src/libmps/system/threading.c)

本次对照已经验证该安装响应 `MPS_JOBS=1`，并消除了所测小段的主要开销；没有直接采样默认线程池数量，故不声称实际创建了多少线程。原构建目录当前不可用，上游源用于解释机制，安装二进制说明与真实环境变量对照是运行行为证据。

独立 `desolver` CLI 接受一个 YAML 并执行一个 Job，没有通用的持久 `RegularRun` 服务。官方 WSTP 路线则支持 `LoadSystem → diffeqcache` 与按系统编号复用的 `calcrun`；这是另外的缓存接口，不是本实验采用的优化。

## 完整网格：同一冻结源码 A/B

在 `Workspace.environment` 集中声明 `MPS_JOBS=1` 后，另建两个新 run，使用完全相同的当前冻结源码、原真实边界、12个ε样本及154位／308阶设置。A组通过 `/usr/bin/env -u MPS_JOBS` 恢复原默认线程环境；B组正常继承当前单线程环境。两组均由 JobRunner 限定CPU100、180秒作业预算。

| 当前同源码 A/B | MPSolve默认线程环境 | `MPS_JOBS=1` |
|---|---:|---:|
| 外层 job wall | 58.194755s | 14.223752s |
| probe wall | 57.975475s | 14.060464s |
| 108次 C++调用合计 | 44.141993s | 0.783223s |
| prepare | 7.002846s | 6.418155s |
| check | 6.728244s | 6.728064s |

两组都通过原数学验收；各108份 solution，共216份，全部与 H8 原基线逐字一致。数值配置完全相同，调用的 `bubble_grid_probe.py` 在实验前后逐字未变。外层 job wall 的同源码改善为 **4.0914倍**，比小段的78.17倍更能反映完整网格中准备与验证的固定成本。

这是一轮完整网格 A/B，不是多轮性能统计。证据为 `experiments/20261030_3h/H32_current_source_ab.json`，`passed: true`；新 job ID 为 `h32_ab_20261029_224911_default` 和 `h32_ab_20261029_224911_mps_jobs1`。本机复现实验脚本为 `scripts/grid_thread_ab_h32.py`，服务器保留同目录 `H32_current_source_ab.py`。

此前父代理还做过一次历史基线比较：57.7648秒 → 15.0958秒，3.8265倍；108解亦全部逐字一致，C++合计43.9337秒 → 0.78467秒，证据为 `H32_real_grid_mps1.json`。**该历史比较与上面的当前同源码 A/B 是不同测量**，不可拼接为同一组数据；后者专门排除了历史脚本与当前脚本间续算记录等小差异。

## 证据与适用范围

- 原环境八次：`experiments/20261030_3h/H32_profile/report.json`。
- 单线程八次：`experiments/20261030_3h/H32_profile_mps_jobs1/report.json`。
- 汇总：`experiments/20261030_3h/H32_profile_comparison.json`，`passed: true`。
- 执行器记录：`jobs/h32_profile_20261030/` 与 `jobs/h32_mps_jobs1_20261030/`，均为实际 `SUCCEEDED`。
- 测量脚本：本机 `scripts/profile_regular_run_h32.py`；服务器保留两份一次性测量脚本，第二份只改变输出目录，线程设置由 JobRunner 环境传入。

78.17倍仅适用于这个固定小段；当前同源码完整网格实测为4.0914倍。复杂两圈拓扑也可能有不同瓶颈。本结论不外推既有 Dim6／Dim8 生产耗时，本实验没有改变这些旧生产程序或重跑其拓扑。

取得本对照证据后，父代理批准并在本脚手架的 `Workspace.environment` 集中设置 `MPS_JOBS=1`，与已有单线程环境约定一致。采用此设置后的最终验证已经完成：

- 真实连接链六项任务均通过，用时158.030808秒，每项只执行一次；Ward审核节点的阻断与继续机制得到验证，最终科学审核仍未批准。证据为 `experiments/20261030_3h/FINAL_real_connected.json`。
- 绑定CPU100的完整回归为 **60项通过，80.20秒**。结果为 `experiments/20261030_3h/FINAL_pytest_result.json`，日志为 `experiments/20261030_3h/FINAL_pytest_round13.log`。

当前同源码 A/B 的外层 job wall 比值精确到五位小数为 **4.09138倍**。这些最终检查均在集中采用 `MPS_JOBS=1` 之后进行。官方 WSTP 缓存接口另有可用实验版本，但尚未切换为默认；其验收与收益由单独文档记录，不能与本环境变量对照混为同一个优化。
