# H22：计划明确标记的中间人工检查点

TaskSpec 可加 `"requires_review": true`。默认是false，已有preset不变；仅用户或计划明确指定的少数关键节点需要这个审核，例如某个具有明确物理定义的Ward检查输出。

该任务实际成功且报告通过后，工作流返回 `AWAITING_TASK_REVIEW`。其结果在当前attempt获批前不能释放给下游；`watch`、重启和`recover`不会代替人作决定。检查报告后继续使用同一个review命令：

```sh
.venv/bin/python -m hep_agent.cli inspect RUN_ID
.venv/bin/python -m hep_agent.cli review RUN_ID --approve --reviewer YOUR_NAME --note "Reviewed the marked check and its scope."
.venv/bin/python -m hep_agent.cli watch RUN_ID
```

拒绝则使用 `--reject`，全run进入REJECTED，后继不提交；`continue_independent`不能覆盖人的拒绝。已经运行的独立worker不会被强杀。等待这个检查点时控制图暂停新提交，因此应只标记需要人判断的关键任务，而不是给所有普通数值任务都加审核。

`task_reviews[task_id]`记录决定、reviewer、时间、note、synthetic标记和对应attempt/job/report路径。旧attempt的批准不自动释放新attempt。审核复用现有ReviewDecision校验，test_harness仍只用于integration_test；CLI名字字段依旧是操作记录，并非身份认证系统。

完整计划审批和最后科学审核继续保留。本机制不会把数值报告passed自动提升为物理验收，也不定义或替代Ward identity本身。

真实小进程验收分别检查批准与拒绝：报告已通过但未审时后继零提交；新进程watch仍停在同一审核节点；批准才继续到最终科学待审；拒绝阻断。测试明确使用synthetic integration决定，不声称人已接受物理结果。
