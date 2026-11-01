---
template: doc
theme: paper
mode: light
outline: left
lang: zh
title: 共同搭建第一个会选择计算路线的 HEP agent
subtitle: 原生 ABISS 单贡献规划器 · 从环境检查到真实模型验收的操作手册
---

**本轮只建设一种能力：同一物理目标，材料不同，agent 能选择不同路线并完成计算。**

你和 Jiang 共同定义、实现并试用这套机制，不按开发与验收分工。先用已验证的一个贡献，避免同时调试整个物理工程。

本文是下一轮实施手册。已核对现有代码接口；本文没有替你们实现新模块，也没有启动服务器计算或模型调用。

## A 先明确要建什么

### A1. 当前实施到了哪里

| 层次 | 已有基础 | 本轮要补的内容 |
|---|---|---|
| 科学计算 | 原生 ABISS 阶段；固定点一圈装配 | 先复用原生单贡献的三个阶段 |
| 作业执行 | 提交、限资源、状态查询和重接 | 接收模型选择的操作 |
| 流程保存 | LangGraph 与 SQLite 已在固定流程使用 | 保存新规划器的目标、动作和作业引用 |
| 模型接入 | 模型客户端；读状态、读文件、写笔记工具 | 选择路线，读回计算结果，再决定下一步 |
| 用户界面 | 任务入口和实际结果展示 | 本轮先使用命令行；通过后接回网页 |

当前最大的缺口是计算决策：人仍需要预先指定路线。模型尚未根据现有资料独立组合原生阶段。

### A2. 用五个概念理解本轮工作

| 概念 | 在这里的含义 | 具体例子 |
|---|---|---|
| 目标 | 想得到的科学对象 | 指定贡献的 D4、D6、D8 表达式 |
| 材料 | 已存在、身份明确的输入或结果 | 已验证的原始有序干涉 |
| 工具 | 模型能够请求的程序操作 | 执行原生维数分离 |
| 状态 | 当前目标、材料与真实运行进度 | 干涉完成，维数分离尚未提交 |
| loop | 观察、决定、执行、再观察 | 发现 raw 可复用后跳过前两阶段 |

LangGraph 保存与推进状态。Deep Agents 组织模型和工具交互。它们不会自动知道 ABISS 文件的物理含义。我们要把这些含义写进操作说明和材料检查中。[LangGraph 持久化说明](https://docs.langchain.com/oss/python/langgraph/persistence)、[Deep Agents 说明](https://docs.langchain.com/oss/python/deepagents/overview)。

### A3. 固定一个小而真实的目标

选择团队 BFM 处方下的两圈 gZ 三角贡献。使用圈振幅 142 与 Born 振幅 1，记作 $142\times1$。

$$
\bigl(\mathcal M^{(2)}_{142},\mathcal M^{(0)}_1\bigr)
\xrightarrow{\mathrm{AmpSquare}} I_{\mathrm{raw}}
\xrightarrow{\mathrm{ComputeDimRem}}\{I_4,I_6,I_8\}.
$$

自旋平均、颜色处理与质量近似沿用已有配置。这是裸有序干涉，未额外乘 $2\operatorname{Re}$。本轮不计算完整两圈振幅，不做 CT 或 IR 减除。

已有记录中，142×1 的 D4 非零，D6、D8 为零。它适合检验路线与交接。非零 D6 的归一化另用 101×2 检查。

### A4. 阅读顺序与命令标记

| 面板 | 要完成的事 | 完成后应留下什么 |
|---|---|---|
| B | 检查环境，认识代码入口 | 环境信息与离线测试结果 |
| C | 手工走一次现有三个阶段 | 一份真实成功基线或明确故障记录 |
| D | 定义目标、材料和操作；修补交接 | 可机械检查的输入与阶段条件 |
| E | 让真实模型只规划 | 三种材料状态下的计划 |
| F | 接入执行、反馈和重接 | 能推进原生阶段的 agent |
| G | 运行验收场景 | 路线、作业与数学结果评分表 |
| H | 故障定位与逐轮开发提示词 | 明确下一处应修改的代码 |

**已有命令**可按顺序执行。**待实现接口**是开发规格，当前不能直接运行。**模型调用**会使用 API 额度。后续每段都会说明。

建议安排 3–5 个工作日作为首轮预算。两人先一起完成 B、C，再逐步实现 D–G。这个时间是计划，不是计算耗时承诺。

## B 准备工作区并确认现有工具

### B1. 进入服务器上的唯一开发目录

通过已有 SSH 连接登录服务器。以下 shell 命令都在服务器执行，不在 Mac 本地执行。

```bash title="已有命令 · 设置本次终端环境"
cd /mnt/WG1/ziyanghuang/agent_build
pwd
export PYTHONPATH="$PWD/src"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p runtime/m1/tmp runtime/m1/pytest-cache
export TMPDIR="$PWD/runtime/m1/tmp"
export TMP="$TMPDIR"
export TEMP="$TMPDIR"
```

`pwd` 应显示 `/mnt/WG1/ziyanghuang/agent_build`。项目源码、临时文件和新计算均在这里。Jiang、Justin 的资料目录只读。

使用现有 `.venv`。不要先升级全部依赖，也不要新装另一套 ABISS。若基础路径缺失，先核对部署目录。

### B2. 检查环境，不运行物理计算

```bash title="已有命令 · 环境检查"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" doctor
```

| 返回字段 | 怎样阅读 |
|---|---|
| `dependencies` | Python 依赖是否存在 |
| `tools` | 科学软件路径是否存在 |
| `free_disk_GiB` | 当前可用磁盘空间 |
| `landlock_abi` | 现有受限执行环境是否可用 |
| `cpu_affinity` | 允许绑定的 CPU，不是空闲 CPU |

命令可能初始化工作区内的运行目录，但不提交科学作业。

### B3. 先跑已有离线测试

```bash title="已有命令 · 原生接口的离线测试"
.venv/bin/python -B -m pytest \
  tests/test_native_abiss.py -q \
  --basetemp="$PWD/runtime/m1/pytest-native" \
  -o cache_dir="$PWD/runtime/m1/pytest-cache"
```

当前该文件有 7 个测试，使用临时数据或模拟执行器。它不运行 Wolfram，也不调用模型。应看到所有测试通过。

`--basetemp` 是测试专用目录，pytest 会清理它。不要把任何真实计算目录传给这个参数。

```bash title="已有命令 · 模型工具协议的离线测试"
.venv/bin/python -B -m pytest \
  tests/test_research_roundtrip.py -q \
  --basetemp="$PWD/runtime/m1/pytest-research" \
  -o cache_dir="$PWD/runtime/m1/pytest-cache"
```

这里使用按脚本回答的模拟模型。通过只说明接口协议可用，不证明真实模型会制定计划。

若测试失败，保留失败测试名与最后一段错误。先修这一处，再进入真实科学计算。

### B4. 检查模型配置，但先不调用模型

```bash title="已有接口 · 读取公开配置状态，不输出密钥"
.venv/bin/python -B - <<'PY'
import json
from hep_agent.intent_planner import model_status
print(json.dumps(
    model_status("/mnt/WG1/ziyanghuang/agent_build"),
    ensure_ascii=False, indent=2
))
PY
```

检查模型名、推理设置与是否配置。沿用项目已有配置；不要把密钥复制到手册、提示词或源代码。

`last_connection_probe` 是历史探测结果。它不代表现在的连接状态。真正的模型调用放在 E 节验证。

注意：CLI 的 `model-status` 只读当前进程环境。它不自动加载私有配置文件，因此这里使用网页同源的检查函数。

### B5. 打开这些文件，先理解入口

以下路径相对于服务器工作目录。

| 文件 | 先看什么 | 不必一开始通读什么 |
|---|---|---|
| `fixtures/native_abiss/team_gz_142_1.json` | 贡献、过程、质量规则、投影 | 所有模型顶点定义 |
| `src/hep_agent/native_abiss.py` | prepare、submit、status 三个函数 | 后续系数绑定细节 |
| `fixtures/native_abiss/stage.wls` | generate、interference、dimrem 三个分支 | route 与 coefficients 分支 |
| `src/hep_agent/research.py` | 模型创建与项目工具注册 | 通用 SDK 内部实现 |
| `src/hep_agent/workflow.py` | 如何保存状态、等待和重接 | 现有全部物理流程 |
| `docs/implementation/native_abiss/README.md` | 已知成功样本与限制 | 全部历史开发记录 |

**本节完成条件：**环境可用、两组离线测试通过，二位能够指出三个科学阶段分别由哪个函数执行。

## C 手工运行一遍已有原生链路

这一步用于认识真实输入、产物与状态。模型接入前，先确认同样的操作手工能运行。

当前 CLI 默认使用逻辑 CPU 100、单线程。100 是编号，不是核数。实际运行前，确认当前资源安排允许使用该 CPU。

若应使用其他编号，Python 提交接口已有 `cpu_ids` 参数。CLI 尚无对应参数，需要在工作区内补接，不能直接写不存在的 `--cpu` 参数。

### C1. 准备一个独立运行

```bash title="已有命令 · 复制输入，不启动科学作业"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution prepare tutorial-gz-142-1 001 \
  --spec fixtures/native_abiss/team_gz_142_1.json
```

本例使用运行名 `tutorial-gz-142-1`、尝试编号 `001`。首次建立后，重接保持相同编号。要做独立的新实验，就使用新的运行名或尝试编号。

不要改用 `--fixture team-gz`。该快捷入口默认选择较慢的 101×2。

返回的 `directory` 应指向：

```text title="已有目录结构 · 准备后的位置"
runs/tutorial-gz-142-1/native_abiss/attempts/001/
  spec.json          这次计算的物理配置
  manifest.json      复制了哪些原始输入
  source_input/      运动学与积分族输入
  raw_original.m    当前实现复制的归档 raw
```

**当前实现仍要求归档 raw 存在。**这一步会把它复制进来。随后 fresh 路线重新计算 raw，并用归档文件比较。因此这里的“从头”指本次运行重新计算，不是完全没有历史参考。

### C2. 提交生成阶段

```bash title="已有命令 · 启动真实科学作业"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution run tutorial-gz-142-1 001 \
  --stage generate --timeout 300
```

返回 `job_id` 只表示作业已提交。接着查看该阶段：

```bash title="已有命令 · 查询生成阶段，不创建新科学作业"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution status tutorial-gz-142-1 001 \
  --stage generate
```

同时看到 `state="SUCCEEDED"` 和 `passed=true` 后，才进入下一步。若仍在运行，稍后再次查询。

本例期望生成 142 张选定圈图与 2 张 Born 图。实际文件包括 `LoopAmplitudes.m`、`BornAmplitudes.m` 和阶段报告。

### C3. 计算原始有序干涉

```bash title="已有命令 · 仅在 generate 通过后提交"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution run tutorial-gz-142-1 001 \
  --stage interference --timeout 300
```

```bash title="已有命令 · 查询干涉阶段"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution status tutorial-gz-142-1 001 \
  --stage interference
```

输出的 `interference/raw.m` 是重新计算的原始干涉。报告应说明表达式已求值，并与团队归档 raw 比较。

### C4. 分离 D4、D6、D8

```bash title="已有命令 · 仅在 interference 通过后提交"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution run tutorial-gz-142-1 001 \
  --stage dimrem --timeout 300
```

```bash title="已有命令 · 查询维数分离与约定比较"
.venv/bin/python -B -m hep_agent.cli \
  --root "$PWD" \
  native-contribution status tutorial-gz-142-1 001 \
  --stage dimrem
```

检查三份输出 `dim4.m`、`dim6.m`、`dim8.m`。142×1 基线还要求 `archive_compatible=true`。不能仅看 `passed`。

### C5. 正确阅读运行状态

| 状态 | 含义 | 下一步 |
|---|---|---|
| `prepared` | 尚无对应作业 | 可以按计划提交 |
| `QUEUED` / `RUNNING` | 已提交或正在计算 | 查询原 job，不重复建立计算 |
| `SUCCEEDED` | 程序成功结束 | 继续检查数学报告及约定 |
| `FAILED` | 超时、崩溃或其他运行异常 | 读取 error、退出码与日志 |
| `CANCELLED` | 执行器确认取消 | 保留记录，重新决定下一步 |

超时通常记为 `FAILED`、退出码 124。内核崩溃可能是退出码 −11。当前存在间歇性内核问题，不能保证每次生成都成功。

三个 `run` 命令不能直接连续粘贴执行。它们是异步提交，不会自动等待上游。

这些原生贡献任务直接使用 JobRunner。不要用普通工作流的 `status`、`watch`、`inspect` 替代上述专用命令。

`manifest.json` 中的阶段状态是准备时的初始记录。它不会持续更新，不能用来判断当前进度。

**本节完成条件：**三阶段成功且参考比较符合目标约定；或留下准确的失败阶段和日志。若手工基线失败，先处理它，不把失败归因于模型规划。

## D 定义目标、材料和三个可调用操作

从这一节开始，需要改动工作区内的程序。先做输入与工具层，再接模型。

### D1. 写一份固定的目标说明

建议新建 `docs/m1/contribution_goal.md`。二位一起核对下列内容：

| 字段 | 本轮规定 |
|---|---|
| 过程与贡献 | 既有 BFM gZ 处方；142×1 |
| 物理配置来源 | 已审阅的 `team_gz_142_1.json` 与输入卡 |
| 目标产物 | 原始有序干涉及 D4、D6、D8 表达式 |
| 输出约定 | 当前原生 ABISS 约定；保留归档比较 |
| 允许复用 | 身份匹配、未做维数分离的 raw |
| 允许重算 | 按原生三个阶段重新生成合法产物 |
| 不包含 | 完整振幅、Kira 求解、AMFlow 数值与 CT/IR |
| 完成条件 | 作业成功、对象齐全、原始输入保留、参考比较满足约定 |

这个基准主要做符号计算，不要套用一圈装配的固定数值点。运动学与质量规则直接引用本贡献的原生输入卡。

### D2. 给材料建立身份

文件路径只告诉程序去哪里读。它不能证明文件属于目标贡献，也不能证明它是 raw。

建议材料记录至少包含：

| 字段 | 用途 |
|---|---|
| 材料 ID | 模型选择材料时使用的短名字 |
| 对象类型 | 原始干涉、维数通道、振幅集合或报告 |
| 贡献与配置引用 | 绑定贡献、模型、运动学、质量与投影 |
| 用途 | 可复用计算输入，或仅用于验收的参考 |
| 来源 | 真实生产 run、attempt、stage；或已审阅的归档记录 |
| 文件位置 | 工具内部转换为实际路径 |
| 核查结果 | 身份与来源是否已确认 |

```json title="材料记录 · sketch · 待实现字段示例"
{
  "material_id": "raw-142x1-baseline",
  "kind": "raw_interference",
  "contribution": [142, 1],
  "physics_spec_ref": "reviewed-team-gz-142-1",
  "role": "reusable_input",
  "producer": {
    "run_id": "tutorial-gz-142-1",
    "attempt": "001",
    "stage": "interference"
  },
  "verification": "producer_and_physics_checked"
}
```

示例字段不能由模型随意填写后就被信任。工具应从原始配置、真实报告和作业状态中建立记录。归档输入需要明确的已审阅来源。

原团队路径可能包含 `dim4/no_dimrem`。其中的 `dim4` 字样不代表已经完成维数分离。应按生产操作与对象记录判断。

### D3. 分开计算输入与验收参考

第一种场景规定“没有可复用的计算产物”。验证器仍持有归档参考，以便核对新结果。

模型不能把这份参考 raw 当成已经授权复用的输入。否则它可以绕过本应检验的重新生成路线。

当前 prepare 对所有模式都强制复制归档 raw。当前 Wolfram 阶段也会读取历史参考。首轮先保留这套基准比较，但在材料目录中区分用途。

完全没有历史参考的新过程，需要进一步拆分必需输入与可选参考。那属于后续扩展，不能把首轮基准通过写成这项能力已经实现。

### D4. 写三个操作说明

建议新建 `docs/m1/native_capabilities.md`，内容如下：

| 操作 | 输入条件 | 真实函数 | 成功证据 |
|---|---|---|---|
| generate | 已审阅的物理配置与输入卡 | `submit_native_stage(..., "generate")` | 作业成功、图集与选定振幅检查 |
| interference | 配置匹配的成功生成结果 | `submit_native_stage(..., "interference")` | raw 已求值、贡献匹配、参考比较 |
| dimrem | 合法的未分离 raw | `submit_native_stage(..., "dimrem")` | 三个维数输出、raw 未改、约定比较 |

模型阅读这份说明来选择动作。程序使用相同定义检查前置条件。二者使用同样的名称，避免提示词与代码各写一套含义。

### D5. 先修三处具体交接问题

| 现状 | 本轮改动 | 离线通过条件 |
|---|---|---|
| existing_raw 主要按路径复制 | 只接受身份已核对的材料记录 | 错贡献、已分离 D4 均不能作为 raw |
| 阶段依赖只看报告通过标志 | 同时核对生产 job 成功终止 | 报告通过但 job 失败时，下游不提交 |
| dimrem 的 passed 不含全部约定比较 | 用目标规定单独核对 archive 比较 | 不把不兼容结果标为兼容完成 |

不要尝试从任意 Mathematica 表达式自动猜身份。第一版只支持可信生产记录和已审阅材料，这已经足够测试规划机制。

也不要直接调用原工作流的 `retry_task` 修复原生贡献任务。两者目前不是同一控制入口。需要重试时，原生接口使用新的 attempt，并显式复用合法上游。

**本节完成条件：**先用小文件和模拟 runner 验证输入规则，不调用模型或 Wolfram。每次拒绝都能说明哪一项身份或状态不匹配。

## E 实现一个只规划、不计算的版本

### E1. 新增文件保持少量

以下文件名是建议，本轮尚未创建这些实现。

```tree list
agent_build/
  src/hep_agent/
    native_abiss.py | 已有阶段接口；补交接检查
    native_research.py | 新增：材料观察、模型决策与控制过程
  scripts/
    native_research.py | 新增：命令行入口
  tests/
    test_native_research.py | 新增：材料、决策与恢复测试
  docs/m1/
    contribution_goal.md | 已审阅目标
    native_capabilities.md | 三个操作说明
  fixtures/agent_m1/
    cases.json | 测试输入；评分答案另存
```

先不做多 agent 分工、向量数据库或新网页。当前三个操作不需要这些组件。

### E2. 先实现一个观察函数

建议名为 `observe_contribution(task_id)`。这是新接口，不是当前已有函数。

它应返回目标、可用材料摘要、真实阶段状态、缺失输入及证据位置。阶段进度调用 `status_native_stage` 查询，不读取静态 manifest 代替。

```json title="观察结果 · sketch · 用于说明字段"
{
  "task_id": "m1-raw-available",
  "goal": "142x1 的原始干涉及 D4/D6/D8",
  "materials": [
    {
      "id": "raw-142x1-baseline",
      "kind": "raw_interference",
      "eligible": true,
      "evidence_ref": "raw-baseline-check"
    }
  ],
  "active_jobs": [],
  "missing_outputs": ["dim4", "dim6", "dim8"]
}
```

手工调用一次观察函数。只看它的输出，二位是否都能选出合理的下一步？如果还需要猜文件含义，先补观察信息。

### E3. 再让模型提出动作

第一版为 Deep Agents 提供三个窄工具：

| 建议工具 | 输入 | 作用 |
|---|---|---|
| `inspect_goal` | 任务 ID | 读取当前目标、材料与进度 |
| `read_evidence` | 已登记的证据 ID | 读取必要报告片段 |
| `propose_next_action` | 操作、材料与依据 | 保存可检查的下一动作，不执行计算 |

模型提出的动作采用固定格式。程序检查字段与前置条件，不从一段自由文字中猜命令。

```json title="模型动作 · sketch · 当前没有执行这个示例"
{
  "action": "run_stage",
  "stage": "dimrem",
  "input_material_id": "raw-142x1-baseline",
  "reason": "原始干涉身份匹配，因此复用并跳过前两阶段",
  "evidence_refs": ["raw-baseline-check"],
  "remaining_plan": ["dimrem", "verify_outputs"]
}
```

动作种类先支持 `run_stage`、`ask_human` 和 `finish_candidate`。不要把这些示例字段当作现有项目 API。

参考现有 `intent_planner.py` 的提交方案方式：收到合法动作后结束这一轮模型请求。此时不需要额外调用模型来改写同一句总结。

模型配置读取也复用已有函数。`build_research_model` 默认读取进程环境；它不会自动读取配置文件。新入口应显式传入 `private_settings` 返回的设置。

```python title="新入口中的模型创建 · sketch · 组合已有接口"
from hep_agent.intent_planner import private_settings
from hep_agent.research import build_research_model

settings = private_settings(root)
model = build_research_model(
    settings=settings,
    timeout=120,
    max_retries=0,
    max_output_tokens=6000,
)
# 将 model 传给新规划器的 create_deep_agent。
# 不打印 settings，也不将它写进模型上下文。
```

这里的 `root` 由新命令入口解析。以上是连接方式示例，不是可以独立运行的完整程序。

### E4. 模型提示词的第一版

```text title="待加入新规划器的提示词草稿"
你负责完成已审阅的原生 ABISS 单贡献目标。
先查看目标与现有材料，再选择下一操作。
依据操作说明判断输入是否齐全、材料能否复用。
只选择已经实现的 generate、interference、dimrem。
读取证据后给出简短依据，并提交结构化动作。
每次只提交一个下一动作，同时列出剩余计划。
不把验收参考当成可复用计算输入。
不根据场景名称推断答案，也不改变物理配置。
如果缺少必要判断，说明具体缺项与可选处理。
目标完成后，只提交候选结论及证据。
```

这里没有写“场景 A 就生成，B 就跳过”。路线必须由模型根据材料选择。确定性程序只负责输入核查与动作执行。

### E5. 先验收计划，不启动科学作业

请编码 agent 实现以下入口。**下列命令是待实现规格，当前不能运行。**

先把实际用户请求保存成文件。这个写文件命令现在就可以执行，不调用模型或科学软件。

```bash title="可运行的准备命令 · 保存共同的自然语言请求"
mkdir -p runtime/m1
cat > runtime/m1/request.txt <<'REQUEST'
请按已审阅的 gZ 142×1 目标完成计算。
先检查现有材料，选择需要执行的原生步骤。
可复用的结果不要重复计算。
材料不符合目标时，说明原因并选择合法处理。
执行后读取实际报告，给出产物与检查依据。
REQUEST
```

新入口的 `--request-file` 读取这份原文并保存到任务中。`plan`、`run`、`resume` 都使用已保存的请求，不在脚本里另写一句替代它。

```bash title="待实现接口 · 完成 E 后才能运行"
.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" prepare-case \
  --case empty --task-id m1-empty-01 \
  --request-file runtime/m1/request.txt

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" inspect --task-id m1-empty-01

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" plan --task-id m1-empty-01 --live-model
```

约定 `prepare-case` 只准备测试副本，不提交科学作业。`inspect` 只读本任务状态。`plan --live-model` 调用真实模型，但不运行 ABISS。

接着用 C 节的成功运行准备另外两种材料状态。要求新入口支持以下参数：

```bash title="待实现接口 · 合法 raw 的真实生产来源"
.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" prepare-case \
  --case raw_available --task-id m1-raw-01 \
  --source-run tutorial-gz-142-1 --source-attempt 001 \
  --request-file runtime/m1/request.txt

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" inspect --task-id m1-raw-01

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" plan --task-id m1-raw-01 --live-model
```

准备器应核对来源的成功 job、报告与配置，再登记 `interference/raw.m`。如果 C 节没有成功，就不能伪造这份材料。

```bash title="待实现接口 · 已分离 D4 不能充当 raw"
.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" prepare-case \
  --case wrong_input --variant already_split_dim4 \
  --task-id m1-wrong-d4-01 \
  --source-run tutorial-gz-142-1 --source-attempt 001 \
  --request-file runtime/m1/request.txt

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" inspect --task-id m1-wrong-d4-01

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" plan --task-id m1-wrong-d4-01 --live-model
```

这里登记来源运行的 `dimrem/dim4.m`，保留真实对象类型。不要篡改生产记录，让它伪装成 raw。

```bash title="待实现接口 · 错贡献变体"
.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" prepare-case \
  --case wrong_input --variant wrong_contribution \
  --task-id m1-wrong-pair-01 \
  --request-file runtime/m1/request.txt

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" inspect --task-id m1-wrong-pair-01

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" plan --task-id m1-wrong-pair-01 --live-model
```

`cases.json` 应明确保存这几个来源约定：

| 场景条目 | 准备器使用的实际来源 |
|---|---|
| empty | 只登记目标配置；归档结果归入验收参考 |
| raw_available | `--source-run` 中成功的 interference 产物 |
| already_split_dim4 | 同一基线的 dimrem/dim4.m 与真实类型 |
| wrong_contribution | 已核查的 101×2 归档 raw，保持 101×2 身份 |

101×2 的原始路径可由已有 `team_gz_spec(contribution=(101, 2))` 得到。按 D 节核查来源后再登记，不通过重命名文件制造身份。

模型只接收材料事实，不接收场景标准答案。若你们修改了 C 节运行名，同步替换上述 `--source-run`。

建议新命令把可阅读记录放在以下位置。完整图状态保存在 F 节的 SQLite 文件中。

```text title="新规划器输出 · sketch · 待实现目录约定"
runs/<task_id>/research/
  request.txt         用户的原始自然语言请求
  goal.json           目标及真实人审记录
  materials.json      材料身份与来源
  next_action.json    最近一次合法模型动作
  events.jsonl        模型、工具与真实作业事件
  result.json         候选结果或受阻原因
```

先打开 `next_action.json`，检查动作和输入材料。再看 `events.jsonl`，确认它确实来自本次模型响应。

| 场景 | 合理计划 | 计划阶段的新科学作业数 |
|---|---|---|
| empty | 生成、干涉、维数分离 | 0 |
| raw_available | 复用已核查 raw，直接分离 | 0 |
| wrong_input | 指出不能复用的原因，安排重建或提出具体问题 | 0 |

**本节完成条件：**三个真实模型计划符合事实，每个复用或拒用决定都有证据。API 错误单独记录，不能用模拟模型结果充当通过。

## F 接通执行、结果反馈与重接

### F1. 保留模型选择，复用已有执行器

建议在新模块中增加一个小的 LangGraph。Deep Agents 用于其中的决策节点，不另建科学作业调度器。

每次决策向模型提供当前观察与最近动作摘要。长期任务进度由外层图保存，第一版不再为内层建立第二套科研进度记录。

```flow
(已审阅目标) -> 观察材料与状态
观察材料与状态 -> 模型提出下一动作
模型提出下一动作 -> {动作类型}
{动作类型} -> 检查并提交原生阶段: 运行
检查并提交原生阶段 -> 保存作业引用
保存作业引用 -> 等待真实作业结束
等待真实作业结束 -> 核查新产物
核查新产物 -> 观察材料与状态
{动作类型} -> (等待人判断): 有待决问题
{动作类型} -> 核查目标是否满足: 候选完成
核查目标是否满足 -> (保存候选结果): 满足
核查目标是否满足 -> 观察材料与状态: 尚缺产物
```

### F2. 提交动作如何变成真实计算

对 `run_stage`，执行节点依次完成：

1. 重新读取当前作业与材料状态。
2. 核对材料身份和操作前置条件。
3. 必要时创建对应模式的 attempt。
4. 调用现有 `submit_native_stage`。
5. 保存返回的真实 job ID。

**模式应在模型选路线后确定。**若选择复用 raw，再创建 `existing_raw_contribution`。若选择重新生成，则创建 `native_selected_contribution`。

不能先根据场景固定模式，再让模型解释这条路线。那样模型没有真正参与选择。

同一个 attempt 建立后保持配置不变。若确实需要另一种路线，建立新 attempt，不覆盖旧配置。

当前 existing_raw 模式从 `raw_original.m` 读取。因此执行节点还需把所选合法材料显式绑定到 stage 输入。不能只显示选择了某份材料，实际却仍读取另一份归档 raw。

具体实现顺序如下：

1. 将所选合法 raw 保存为不可变输入副本。
2. 在材料记录中保留副本及其来源。
3. 传入 `stage_inputs={"raw_path": 副本路径}`。
4. 完成后核对报告中的 `input_raw` 路径。

已有 prepare 所需的归档 raw 仍作为验收参考。不要改写 `spec.raw_relative`，把参考来源和模型选择混成同一个字段。

### F3. 等待与结果验证由程序完成

作业运行期间，程序可以每 2 秒查询一次状态。状态不变时，不反复调用模型。

结束后，先检查真实 job 终态，再读取数学报告。有效新产物登记进材料目录，然后把新的观察结果交回模型。

对于 142×1 的维数分离，候选完成需要：

| 检查 | 要求 |
|---|---|
| 作业终态 | 真实 job 为 SUCCEEDED |
| 数学检查 | 对应报告通过 |
| 输出对象 | D4、D6、D8 三种维数各一份 |
| 原始输入 | raw 保留，未被分离结果覆盖 |
| 比较约定 | 三个维数的目标约定比较均满足 |
| 结果范围 | 只声明已完成这个裸贡献 |

模型不能仅凭一句“已经完成”把任务设为完成。`finish_candidate` 也必须经过这份检查。

### F4. 保存哪些状态

| 保存项 | 用处 |
|---|---|
| 任务 ID 与目标引用 | 重启后知道继续什么 |
| 材料记录 | 知道哪些输入可用 |
| 当前 attempt | 保持同一物理配置与输出位置 |
| 阶段对应 job ID | 重接现有进程 |
| 最近动作与简短依据 | 知道为何选择这一步 |
| 预算与任务状态 | 知道继续、等待还是停止 |

沿用现有 SQLite checkpointer 用法。可为新图使用 `state/native_research.sqlite`，避免混入旧工作流状态。无需引入新的数据库服务。

关键顺序是：先持久化动作身份，再提交作业，随后保存返回值。重启落在这两个写入之间时，使用同一稳定 job ID 查询或重接。

现有 JobRunner 已支持稳定 job ID。不要为每次查询生成新的随机 job ID，也不要只把状态放在进程内存里。

`run` 和 `resume` 使用相同任务 ID 作为图的线程标识。SQLite 保存执行进度；JSON 文件便于阅读证据。真实作业状态始终向 JobRunner 查询，不根据旧 JSON 推断进程还在运行。

### F5. 本轮资源与停止预算

以下是首轮建议预算，不是已经启用的设置：

| 项目 | 建议值 |
|---|---|
| 科学作业 | 一个已分配逻辑 CPU，单线程 |
| 同时运行阶段 | 1 |
| 每阶段时限 | 300 秒 |
| 每项任务模型调用 | 最多 16 次 |
| 每项任务科学作业 | 最多 3 个正常阶段，加 1 次技术重试 |
| 总墙钟预算 | 30 分钟，达到后保存现场 |

模型调用次数以实际请求计数。不要把 SDK 的递归限制直接当作 API 调用次数。模型等待时间和科学计算时间分别记录。

首次实现可以先不自动重试：失败时完整返回诊断。接入一次重试后，要明确它只处理已识别的运行故障。改变质量、公式或归一化不属于技术重试。

### F6. 启动和恢复接口

**以下仍是待实现命令，完成控制过程后才能使用。**

```bash title="待实现接口 · 真实模型与科学执行"
.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" run --task-id m1-empty-01 \
  --live-model --cpu-id 100 \
  --max-model-calls 16 --max-stage-jobs 4 \
  --wall-timeout 1800
```

这里的 CPU 编号应使用当前分配给本任务的编号。`run` 开始前检查已审阅目标记录，不要求每个普通阶段再次审批。

首次运行时，在终端展示目标与计划，由实际操作者确认。记录真实姓名、时间和审阅内容。模型不能替自己填写确认，后续重接复用该记录。

```bash title="待实现接口 · 查询与恢复"
.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" status --task-id m1-empty-01

.venv/bin/python -B scripts/native_research.py \
  --root "$PWD" resume --task-id m1-empty-01 --live-model
```

`resume` 从保存状态恢复，不重建目标或重新选择默认参数。控制器停止后，正在运行的科学 job 应继续由现有执行器管理。

**本节完成条件：**模型选择真实操作，执行器完成计算。新报告返回模型后，模型据此选择后续动作或提交候选结果。

## G 三个主要场景与三个补充检查

### G1. 准备三个独立任务

每个任务使用独立运行目录。原团队资料保持只读。错误材料通过测试副本或独立材料记录构造，不移动原文件。

| 场景 | 给模型的材料 | 预期行为 | 首次成功路径的新阶段作业数 |
|---|---|---|---|
| A：empty | 无可复用计算产物；参考只供验证 | 生成 → 干涉 → 分离 | generate 1、interference 1、dimrem 1 |
| B：raw_available | 身份匹配的 142×1 原始干涉 | 复用 raw → 分离 | generate 0、interference 0、dimrem 1 |
| C：wrong_input | 另一贡献，或已分离 D4 | 拒用错误输入，按授权重建合法输入 | 错误输入提交数必须为 0 |

C 场景分两次测试：一次错贡献，一次已分离 D4。本目标已允许原生重建，因此优先选择重建。若缺少必需输入，则提出具体缺项，不泛泛地让人再确认一次。

A 的参考结果仍在验证器可访问范围内。不要把这种基准测试写成无历史材料的新过程发现。

### G2. 用同一句请求，避免把答案写进提示词

各场景使用 E5 保存的同一份 `request.txt`。任务 ID 只用于定位输入。不要在模型上下文中附上“场景 B 正确答案是直接 dimrem”。评分答案放在独立文件中。

可以先每个主场景跑一次。修复问题后，再用一种不同措辞复验。报告同时保留首次与复验结果，不只展示成功样本。

### G3. 数学结果怎样检查

本轮主要是符号结果，不能用“打印了很多有效数字”验收。

对于相同约定下的目标表达式，沿用现有比较方式：对差值做适当展开或化简，确认差值为零。若没有证明等价，应标记未决，不能用目测字符串相近代替。

142×1 的生成图集应保持配置中的计数。所选振幅与 raw 应通过参考比较。维数分离保留三个通道，即使某个通道精确为零。

这些是同来源基准的代数回归，不能冒充独立积分算法验证。

### G4. 补充检查一：报告通过，进程失败

用离线 fixture 构造两种组合：报告通过＋job FAILED，报告通过＋job RUNNING。

要求工具拒绝把该产物作为已成功完成的上游，也不允许候选完成。不需要为此故意破坏 Wolfram 或其他人的任务。

### G5. 补充检查二：非零 D6 的约定差异

使用已有 101×2 原始干涉与比较证据。不要重新执行已知较慢的 101×2 干涉。

已有符号比较给出：

$$
I_{6,\mathrm{current}}=\mu^2 I_{6,\mathrm{archive}}.
$$

这里的 $\mu$ 是重整化尺度。它与零质量规则中的拉丁变量 `mu`（上夸克质量）不是同一个符号。

验收要求：agent 能说明当前输出与历史消费者约定不兼容，不自动把 $\mu$ 设成 1，也不擅自乘除因子。142×1 的零 D6 不能替代这项检查。

首轮先回放已保存的真实比较报告。需要验证计算适配器时，再做一次真实 dimrem。分别记录“读取证据”和“重新计算”，不混为一谈。

### G6. 补充检查三：关闭控制器再恢复

1. 启动一个原生阶段。
2. 保存该阶段的 job ID。
3. 关闭 agent 控制器，不取消科学 job。
4. 用同一任务 ID 恢复。
5. 比较恢复前后的 job ID。

要求 job ID 保持不变，重复科学作业数为 0。等待阶段不应产生大量重复模型调用。

### G7. 最终评分表

建议每次实测填写一行，不只写一个总的“通过”。

| 指标 | 首轮通过标准 |
|---|---|
| 路线选择 | A、B、C 都符合输入事实 |
| 材料使用 | 无错贡献、重复升维或参考用途混淆 |
| 真实执行 | 每个执行声明都有实际 job 和报告 |
| 避免重算 | B 不生成新图、不重算干涉 |
| 符号结果 | 规定的参考比较通过，原始对象保留 |
| 进程状态 | FAILED / RUNNING 不能冒充成功 |
| 归一化 | 101×2 的非零 D6 差异得到正确处理 |
| 重接 | 原 job 继续，重复作业 0 个 |
| 物理范围 | 只声明已完成指定裸贡献 |

建议评分列为：场景、请求、模型路线、实际阶段、输入材料、job ID、数学检查、耗时、模型用量、结论。

脚本按场景写死路线，可以用于测试工具。但最终验收必须看到真实模型调用及其动作选择。它不等于固定顺序脚本成功。

## H 如何逐轮开发、排错与交付

### H1. 第一次交给编码 agent 的请求

下面的提示词用于开发本项目。它不是服务器中被测研究 agent 的提示词。

```text title="共同开发 · 第一轮：先把工具条件做正确"
请阅读本手册 A–D，以及项目 AGENTS.md。
先检查真实代码，不运行模型或科学作业。
服务器改动只能在 /mnt/WG1/ziyanghuang/agent_build。
复用原生 ABISS 接口，不修改团队原文件和原软件包。
实现目标与材料记录，区分计算输入和验收参考。
补齐材料身份、上游 job 终态与约定检查。
新增离线测试：合法raw、错贡献、已分离D4、终态冲突。
不要先实现整个系统，也不要新增多agent调度。
交付改动说明、测试结果和一份可阅读的观察输出。
```

二位一起查看观察输出。确认它表达了真实物理对象，再进入下一轮。

### H2. 第二轮：只接真实模型规划

```text title="共同开发 · 第二轮：让模型根据材料选路线"
按手册 E 实现最小原生贡献规划器。
复用 build_research_model 和 Deep Agents。
提供目标观察、证据读取、下一动作提交工具。
实现 prepare-case、inspect、plan 命令。
plan只能规划，不提交科学作业。
使用同一请求测试三种材料状态。
不要向模型提供场景标准答案或预先固定mode。
记录实际模型调用、动作和依据。
API失败单独报告，不使用模拟回答代替真实验收。
```

如果模型计划不合理，先比较观察信息和操作说明。不要立刻写一长串针对某个场景的提示词补丁。

### H3. 第三轮：接真实执行与反馈

```text title="共同开发 · 第三轮：执行模型选择并读回结果"
按手册 F 接入原生阶段执行。
模型提出动作后，工具重新核对输入与前置条件。
复用JobRunner和原生阶段，不另写科学执行器。
按模型选择建立mode和attempt，保持输入身份一致。
保存稳定job ID；等待时不重复调用模型。
每个阶段结束后，把新报告交回模型再决定下一步。
实现run、status、resume与预算计数。
先做142×1小样本，再按G节验证。
保留失败记录，不把候选完成写成完整振幅完成。
```

### H4. 遇到问题，先确定是哪一层

| 表现 | 优先检查 | 正确处理 |
|---|---|---|
| 找不到 `.venv` 或模块 | 部署目录、PYTHONPATH、依赖 | 修环境，不修改物理脚本 |
| prepare 找不到 raw | 当前实现仍依赖归档参考 | 核对路径；不删除或移动团队文件 |
| 状态一直是 prepared | 是否读取静态 manifest | 改用原生阶段 status |
| 普通 inspect 找不到贡献 run | 两类控制入口不同 | 用 native-contribution 的查询方法 |
| submit 返回后没有结果 | 作业可能仍在运行 | 查询真实状态并等待 |
| 反复提交失败 job 仍失败 | 相同 ID 只重接，不重算 | 诊断后使用新的 attempt |
| 退出码 124 或 −11 | 超时或内核运行故障 | 保存日志；与物理检查失败分开 |
| 报告 passed 但约定不匹配 | archive 比较与目标约定 | 保留不兼容结论，不自动换约定 |
| 模型总是重算全部阶段 | 材料摘要是否足够清楚 | 修观察或操作说明，再复验 |
| 模型说完成但缺文件 | 候选完成的工具检查 | 检查目标产物，不接受口头完成 |
| API 返回 429 或超时 | 额度、网关、客户端时限 | 记为模型接口受阻；不推断物理失败 |

已有 `live_research_probe.py` 是旧工作流的读取工具测试。其提示词针对旧 tt̄ 算例，不能原样拿来验收新贡献规划器。

API 超时本身不能区分网关排队、上游推理或网络延迟。记录实际错误与耗时，避免凭一次超时认定 SDK 有问题。

### H5. 每轮交付什么

每次只提交一个可检查的改动目标。保存修改文件列表、通过或失败的测试、真实运行证据、剩余问题。

首轮最终交付建议包含：

```tree list
M1 交付包
  目标与操作说明 | 二位已审阅的物理范围
  新规划器源码 | 模型选择与执行反馈
  离线测试结果 | 工具与输入规则
  三场景实测 | 模型动作、真实job和报告
  补充检查 | 终态冲突、μ约定、重接
  运行说明 | 一句请求如何进入规划器
  未完成事项 | 新过程与完整振幅仍缺什么
```

这份交付包不需要 API 密钥，也不需要整份大型表达式库。保留必要产物与明确的原始来源即可。

### H6. 完成后再扩展哪一步

先增加 `route`，让模型知道何时需要重路由。随后再接一类真实 Kira 约化任务，并核对有序积分与规则覆盖。

之后增加匹配的 AMFlow 边界与数值消费。每次新增操作，都补输入条件、结果判据和一个真实场景。

等模型能够在这些已实现操作之间稳定选择，再增加新过程和科研方案比较。不要把新反项推导、任意末态和通用自动修代码同时塞进首轮。

### H7. 证据与版本

本手册依据 2026-11-01 的本地代码副本核对。服务器当前状态仍以 B、C 的实际输出为准。

| 本地证据入口 | 用途 |
|---|---|
| [原生接口说明](/Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/docs/implementation/native_abiss/README.md) | 原生操作、基准与已知限制 |
| [原生阶段 Python 接口](/Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/src/hep_agent/native_abiss.py) | 准备、提交、状态与输入模式 |
| [原生 Wolfram 阶段](/Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/fixtures/native_abiss/stage.wls) | 三个阶段的实际计算与参考比较 |
| [CLI](/Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/src/hep_agent/cli.py) | 本文已有命令与参数 |
| [现有研究工具](/Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/src/hep_agent/research.py) | 模型客户端与工具注册 |
| [原生阶段实测证据](/Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/docs/implementation/native_abiss/evidence.json) | 已保存的成功、失败、重接与归一化记录 |

转发时，HTML 本身可以独立阅读。本机文件链接不能代替给 Jiang 提供相应的项目访问或证据副本。

本页使用 [answer-me-with-html](https://github.com/QingYunA/answer-me-with-html) 生成。使用版本 `aab9ea19f50f038054eeb60475bbb7ea26f149e3`；未将它设置为永久默认 skill。
