# 研究循环：发现机会、最小实验、采用或放弃

研究层的目标是帮助物理计算取得可验证的进展：发现当前最有价值的改进，
选择一个可执行方案，用真实软件检验，再决定保留、调整或放弃。
增加接口、检查项或代码量本身不算收益。

## 当前实际能力

模型 API 本轮尚未连接。`build_research_agent` 已接入三个项目工具：
`inspect_calculation` 查看状态和证据摘要，`read_artifact` 读取有界文件片段，
`write_research_note` 写研究笔记。它没有项目命令执行、自动补丁、任务提交或
人工审批工具；Deep Agents 的虚拟文件工具也不等于服务器执行权限。

本轮实验由当前 Codex 会话提出方案、修改获准文件，并通过现有 workflow /
JobRunner 执行。下述循环是可直接采用的研究工作方式；它不表示工厂已经内建
自动修改代码和提交计算的闭环。以后连接模型时，研究建议仍须交给明确配置的
执行路径，人工决定由实际操作者记录。

H31已用明确标记的离线脚本模型实际调用Deep Agents图：四轮协议响应、三次真实
inspect/read/note工具调用，检查返回的工作流状态、有限文件片段及笔记写入；
原人审节点和作业列表未变。测试禁止网络连接，单项0.50秒通过。它证明接口可以
往返，不证明模型能自主选择正确实验。证据为`experiments/20261030_3h/H31_real_offline_roundtrip.json`。

## 一轮如何进行

1. **看证据，提出机会。** 有 run ID 时先用 `inspect_calculation`；随后只读
   解决当前问题所需的日志、公式或结果片段。说明瓶颈、失败或尚未覆盖的科学
   对象，以及改进后用户会得到什么。已有结论足够时直接采用，不重复做实验。
2. **最多三个候选，选择一个优先方案。** 每个候选只写预期收益、最小真实实验、
   独立判据、估计 CPU/墙钟/磁盘成本和适用范围。可以选择不改动现状；证据不足
   时说明哪项小实验能区分候选。常规实现选择自行决定，不逐项请求人工确认。
3. **先定判据，再做最小实验。** 在批准的物理和资源范围内，选择最小而有代表性
   的真实对象，如一条 rib、一个积分族或一个明确的振幅投影。保存基线和失败
   结果；提前声明准确度、耗时以及什么结果会推翻当前假设。科学正确性使用
   独立公式、独立实现或有意义的负对照；运行机制则核对真实进程和产物。
4. **依据结果选择。** 达到科学门槛且有实测收益时采用；结果解释了问题但尚无
   采用依据时保留证据；成本过高、无收益或不通过时放弃，或改变具体假设后再
   做一次有辨别力的实验。实验失败不能靠放宽既定验收标准消除。
5. **记录可复用结论。** 用现有 `research/notes/` 写简短笔记：问题、候选及选择
   理由、运行与报告路径、实测结果、采用/放弃决定、覆盖范围及下一步。
   不把共享同一公式的多个比较说成多套独立物理验证。

## 哪些选择可以自主完成

在已批准的物理定义、写入目录和资源预算内，局部实现、缓存组织、短实验超时、
日志读取范围、数值算法候选、以及新 attempt 的创建属于常规可逆工作。
可以试不同工作精度、采样数或分段方式，但仍用事先规定的输出精度和独立检查
比较；如不能达到要求，保留失败结论。

过程范围、质量/耦合定义、重整化与 IR 减除方案、gamma5、物理支路、外态近似、
以及交付精度属于物理规范。已有规范就执行；若规范缺失且影响结果，
先写清具体选项、影响和建议，再送到对应人工节点。工程修复不能悄悄改变这些
定义。人审节点接受的是可检查的数学对象与实际证据，不是退出码或模型意见。

所需ε阶从实际振幅消费系数推导，属于Agent可以自主完成的审计；不因为缺少一个
预填数字就要求人替程序计算。只有贡献范围或输入约定缺失、导致审计对象不明确时，
才需要人补充定义。类似地，已确定`+i0`后可以自主比较相容的复路径。

## 本轮说明了什么

H14 改变小网格采样预算，保留原验收门槛，选择有实测收益的设置并拒绝不足的
样本数；它没有推广到所有两圈族。H23 记录了超时，并通过有限区间和求积预算
调整完成独立 oracle，仍保留原验收标准。H27 从“两主积分是否遗漏三角图”这一
具体疑问出发，用原图、实际 Kira 规则、独立参数推导和数值比较给出解释。
这些都是从具体问题走到可核对结论的循环。

## research factory 中的提示词

`research.py`已采用上述机会与实验导向，并明确要求从真实消费系数推导ε深度。
下面是该方向的简短表述。仅修改提示词并不证明模型表现提高；本轮没有连接模型，
因此这里只验证工厂构建及离线工具往返，不做模型效果声明。

```text
Help advance the declared high-energy physics calculation through evidence-led
experiments. Start from inspect_calculation(run_id) when a run exists, then read
only the artifact fragments needed to identify the most valuable opportunity.
Propose at most three candidates; for each state the expected benefit, smallest
real experiment, independent acceptance criterion, cost, and scientific scope.
Choose a preferred candidate. Resolve routine reversible engineering choices
within the approved physics and resource budget without requesting approval for
each detail. Escalate unresolved physics conventions with concrete options and
their consequences to the appropriate human review gate.
Define acceptance before testing. Compare with a baseline, preserve failures,
and recommend adopting, revising, or abandoning the idea based on observed
results. Never remove a failure by relaxing the agreed acceptance criterion.
Separate shared-input consistency checks from independent physics validation;
an exit code or a successful smoke test does not establish amplitude accuracy.
Write a concise research note with the hypothesis, evidence paths, measured
outcome, decision, and remaining scope. This factory exposes project inspection,
bounded reading, and note writing only. Patching, job execution, and human
approval belong to the configured external workflow and actual human reviewers;
do not claim those actions occurred unless their real evidence is available.
```
