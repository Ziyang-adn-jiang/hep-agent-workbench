# H12：一次读取失败证据

```sh
.venv/bin/python -m hep_agent.cli inspect RUN_ID
```

输出给人或后续研究 agent 的紧凑 JSON：每任务的实际进程状态、当前 attempt、耗时、报告位置、已验证状态及检查摘要。报告中的 `passed` 与 workflow 已验证状态分开，避免把尚未验收的原始文件或退出码0当成科学通过。

成功任务只给摘要，不复制嵌套 evidence 或日志。失败任务附 stdout、stderr、worker_error.txt 和 worker.log 的尾部，每文件最多2000字节，整包日志最多12000字节。报告最多读取2 MiB，只展示最多8项检查，失败项优先；仍提供原文件路径供进一步检查。

下一步候选依据结构化运行证据：执行器确认超时可考虑运行预算重试；报告未通过时检查验证证据；其他进程错误查看原始 executor/worker 记录；人工节点保留给人。工具不从“找不到程序”等日志关键词推断原因，也不自动执行重试、审批或改精度。

读取不会调用模型或推进工作流。实际验证测试包括退出码0但报告失败且日志含误导性文字的真实 Python 作业，以及缺失可执行文件产生的真实 worker traceback，确保两者不会被混为一类。

`status`、`watch`、`review` 等默认输出也复用同一报告摘要：passed、scope、耗时、报告路径和关键检查，省略完整 executions 与嵌套 evidence。需要原始记录时使用 `--full`；完整报告仍保存在原文件和 graph state 中，未被删减。CLI 回归使用带108条执行记录的真实报告，验证默认输出不复制它们，而 `status --full` 能完整取回。
