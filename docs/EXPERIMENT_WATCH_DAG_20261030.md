# 自动推进与按依赖验证：第一轮实验

本轮改动仅涉及控制流程。物理探针、精度、参数及服务器写入范围保持原有定义。当前没有接入模型；这些实验不能视为自主推理或完整 ttbar 计算已经通过。

## 假设与实现

1. 一个有时间预算的 `watch` 能替代反复手动 `advance`，仍在真实人工审核处停止。观察器只读取未变化的作业，不持续写入图 checkpoint。
2. 任务完成后立即验证报告，以验证结果作为依赖条件，可以让快分支继续工作，同时阻断退出码为0但报告失败的任务下游。

没有增加新的后台服务或状态数据库；沿用现有 SQLite、JobRunner 和稳定 job ID。报告通过集合复用已有 `reports` 字段，不引入另一套验证状态。

## 回归验收

- `test_fast_validated_branch_advances_before_unrelated_slow_job`：快 A 完成并通过后，A2 已提交，而无关 B 仍在运行。
- `test_failed_report_blocks_downstream_even_when_process_exits_zero`：A 退出码0但报告失败时，A2 从未提交。
- `test_watch_waits_without_checkpoints_then_restarts_without_duplicate_jobs`：未变化的观察不增加 checkpoint；换一个 Workflow/runner 实例继续后进入科学审核，原 job 不重复提交。
- `test_watch_never_supplies_human_decisions` 与 `test_watch_command_stops_at_existing_review`：API 和 CLI 都停在等待审核的节点。

这些是明确标记的控制流程测试，不是物理计算证据。真实工具验收应另跑既有 Born→Kira/DE/AMFlow 链，由独立报告记录物理检查范围。

```sh
cd /mnt/WG1/ziyanghuang/agent_build
.venv/bin/python -m hep_agent.cli watch RUN_ID --timeout 300 --poll-interval 1
```

运行前先使用已有 `start` 与 `review` 进入批准后的计算阶段。`watch` 不生成审批；到科学审核时由操作者检查报告。

## 边界

观察器超时只结束观察，子进程继续运行。工作流遇到失败会阻止新提交，已启动的独立任务仍可能继续；查看其 job 状态判断实际进程。局部重试 attempt 和自动修复不属于本轮。旧报告的更新时间检查暂保留，待下一轮引入独立 attempt 输出后再简化。
