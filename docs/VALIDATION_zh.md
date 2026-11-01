# v0 服务器验证与实际发现的问题

> 本文是三小时改进循环开始前的v0历史快照。最新实测结果见[循环报告](LOOP_REPORT_20261030.md)；下文“尚未验证”仅描述该快照时刻。

日期：2026-10-30。工作区：`/mnt/WG1/ziyanghuang/agent_build`。

本轮完成了初版框架和真实小算例。测试使用逻辑 CPU100，OMP/MKL/OpenBLAS/NumExpr 均设为1；没有启动 ttbar 两圈生产。服务器写入全部在工作区内，原 HEP 软件、旧脚本和既有数值结果只读。

## 已完成的证据

最终集成运行：`smoke_real_20261030_c`。实际 CLI 在独立进程中完成以下状态转换：

```text
AWAITING_PLAN_REVIEW
  -> WAITING_JOBS (Born)
  -> WAITING_JOBS (Kira + DE + C++)
  -> AWAITING_SCIENTIFIC_REVIEW
  -> TEST_COMPLETE
```

两处审批用的是显式标记的 `test_harness`，只测试审批机制，**没有把模型或测试程序的决定冒充人的物理验收**。在结果审核点执行 `recover`，状态保持等待审核，不会越过这个节点。

| 项目 | 实际结果 | 证据 |
|---|---|---|
| 框架回归 | 23项通过，11.23秒 | `evidence/tests_final.log` |
| FeynArts/ABISS Born | 9项通过；显式9色道求和与独立光子交换平方精确一致 | `runs/smoke_real_20261030_c/born/report.json` |
| Born参考 Ward | 独立Dirac trace的电子与top矢量流收缩均为零 | 同上，`born_vector_current_ward` |
| Kira约化 | 一个主积分；实际导出的 `I2=(d-2)/(2 m2) I1` 精确残差0 | `runs/smoke_real_20261030_c/solver/kira/kira_check.json` |
| DE接口 | 从上述实际约化规则导出 `dF/dx=(1-eps)F/x` | 同目录 `diffeq` |
| AMFlow C++ | `RegularRun` 从1走到2，内部自动分成两段 | `solver/desolver/*/desolver.stdout.log` |
| 数值检查 | ε=1/100和1/200时，相对解析解误差约1.214×10^-43、5.928×10^-44，均小于测试门槛10^-40 | `solver/report.json` |
| 运行边界 | 出界绝对路径、符号链接写入、删除及chmod被拒绝；测试哨兵不变 | 回归测试 |
| 恢复与失败 | 重复提交不重复运行、丢失提交回执可恢复、超时和后台进程正确失败、启动早死不永久排队 | 回归测试 |
| Deep Agents | 真正SDK工厂可以构建，测试模型禁止调用；模型配置未提供 | 工厂回归及 `model-status` |

Born 的脚本内计算约5.23秒，含内核启动和退出约12.33秒。Kira/C++链路含三个Wolfram校验内核启动约21.5秒；其中每个C++样本进程约0.25秒。这是一个一主积分算例的接口验证，不能据此外推完整两圈拓扑耗时。

摘要：`evidence/bootstrap_validation.json`。控制节点原始返回值：`evidence/smoke_c_*.json`。早期失败运行保留在 `smoke_real_20261030_a/b`，便于核对修复理由。

## 实际遇到的问题

| 问题 | 观察与影响 | 本版处理 |
|---|---|---|
| venv缺ensurepip | 默认 `python3 -m venv` 失败 | 在工作区创建without-pip venv，用系统pip的 `--python` 给这个venv安装；没有sudo或全局安装 |
| ABISS加载并非只读 | 加载时可能在FeynArts目录执行 `ln -s` | 复制ABISS/FeynArts至vendor，仅修改副本配置 |
| 原模型断链 | 两个模型链接指向失效的macOS绝对路径 | 仅移除副本中的坏链接，让ABISS在副本中正确重建 |
| 新Wolfram名称冲突 | FeynArts旧别名 `Discard` 碰到受保护系统符号 | 预声明包自己的 `FeynArts`Discard`；没有Unprotect系统符号 |
| ReadForm握手等待 | FormCalc默认Install在写隔离下卡住，首轮120秒超时 | vendor中改为 `Install[LinkLaunch[$ReadForm, LinkProtocol -> "TCPIP"]]`；后续实际加载成功 |
| 固定颜色与颜色求和 | 旧示例给外部夸克相同固定颜色，ABISS结果是求和参考的1/3 | 显式生成9对颜色并求和，3对角非零、6非对角为零；不是拟合乘3 |
| 程序启动器选错Python | 系统Python找不到脚手架模块，早期实现只显示QUEUED | 统一使用工作区venv；增加launcher身份和启动失败检测 |
| 只终止直接子进程不够 | 包装器退出时孙进程可能仍运行 | 保留自有session leader身份，清理自有进程组后回收；相关真实测试通过 |
| 旧封装版本不统一 | 旧AMFlow脚本配置可能指向1.1，当前运行目录是2.0 | 配置精确路径并以实际探针判断兼容，不以目录标签替代验证 |

固定颜色的发现只证明这个旧示例的约定。它**不能推出既有 bbbar 结果有3倍错误**，既有消费者可能在后面单独补了颜色求和，需要单独查消费端。

仍保留的非致命日志：Wolfram/OMP尝试创建共享内存或 `/tmp` 文件时被写边界拒绝，出现 `Warning #179`；这些小算例仍完成并通过数学检查。Kira在新目录中输出过 `table EQUATION already exists`，同时给出零个未约化积分且精确关系校验通过。不能仅用stderr是否为空判定物理成功。

## 版本与隔离范围

实际环境为Python3.12.3、LangGraph1.2.18、langgraph-checkpoint-sqlite3.1.2、Deep Agents0.7.32。完整依赖见 `evidence/requirements.freeze.txt`。HEP软件使用本机既有安装的副本或只读二进制，本轮没有把它们升级为各项目的最新上游版本。

子进程写入由Landlock ABI4限制，seccomp补上该ABI未覆盖的元数据修改。它不是完整容器：目前没有网络隔离、内存cgroup、资源抢占或用户身份认证。任务必须前台运行并继承其进程组；主动脱离session的daemon不在本版支持范围。正式大规模任务需通过生产管理器适配，而非直接套此180秒探针。

## 尚未验证与下一轮重点

1. **同一个ttbar过程的完整ABISS→Kira生产输入**：本版Born检查与tadpole约化检查是两个小算例；只有tadpole的Kira→DE→C++是同一积分的连接链。
2. **AMFlow辅助质量流绝对边界**：目前tadpole用解析归一化边界 `F(1)=1`。还没测试绝对边界生成、Laurent重建或两变量spine/ribs管理器适配。
3. **ttbar一圈与两圈物理完备性**：top反项、弱流/Goldstone身份关系、gamma5、UV/IR有限减除约定及实际ε深度仍要补。独立Born向量流Ward不能代替这些检查。
4. **模型自主研究与修复**：本轮没有模型调用；工厂提供有界读文件与写研究笔记，尚无自动应用补丁或提交计算权限。

下一步应先把一个完整ttbar一圈基准点接入同一套产物和检查协议，补齐top反项及独立对照，再推进两圈首点和大网格。这样能先验证物理接口，同时复用已完成的控制框架。
