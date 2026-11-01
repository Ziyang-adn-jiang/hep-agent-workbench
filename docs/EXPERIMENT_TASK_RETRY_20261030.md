# 局部运行重试：第二轮实验协议

目标：Born 已完成，solver 只因执行时间设置为1秒而失败时，将 solver 时间改为180秒后单独重试，Born 不重跑。科学输入、精度和验证要求不变。

## 接口

```sh
cd /mnt/WG1/ziyanghuang/agent_build
.venv/bin/python -m hep_agent.cli retry-task RUN_ID solver --timeout 180 --reason "increase execution time only"
.venv/bin/python -m hep_agent.cli watch RUN_ID --timeout 300
```

Python 对应 `Workflow.retry_task(run_id, task_id, timeout_seconds=180, reason=...)`。调用本身是明确重试指令；没有自动循环重试，也不生成新的人工批准记录。

## 输出和证据

- `TaskSpec.output_dir` 声明该任务自己的生成产物目录。报告必须位于其中；共享科学输入和已验证上游产物放在该目录之外。
- 适配器以完整路径参数或环境值接收输出位置。重试只重新定位这些明确路径，不改写代码片段、表达式或任意字符串。
- 第二次执行使用 `runs/RUN_ID/attempts/TASK_ID/0002`；相应 job ID 为 `RUN_ID--TASK_ID--attempt-2`。以后次数递增。
- 仅创建必要父目录；像 solver 那样自己 `mkdir(exist_ok=False)` 的适配器仍可运行。如果新目录就是命令 cwd，执行器会先创建 cwd。
- 原 job 和输出保留。图状态只替换失败任务的活动 job/report，成功上游继续复用；`attempts` 和 `retry_history` 记录切换。

本轮只支持恰好一个已失败任务且其下游尚未提交。适配器未声明输出目录或需要改变科学输入时，新建 run；不引入复杂的缓存失效传播。

## 验收

控制流程回归 `test_timeout_retry_uses_new_output_and_preserves_verified_upstream` 使用真实 Python 子进程和真实超时，检查首个 solver 超时后只新增 solver attempt2、上游提交次数为1、旧失败和新报告同时可查、人工科学审核仍待处理。它不是 HEP 数值证据。

服务器实验应使用新的 smoke-plan（包含 `output_dir`），首次提交前将 solver 的 `timeout_seconds` 设置为1。记录 Born 成功后 solver 实际失败的状态，再执行上面的重试命令。对最终报告仍使用原有 Born 和 Kira→DE→AMFlow 验证范围，不扩大物理结论。
