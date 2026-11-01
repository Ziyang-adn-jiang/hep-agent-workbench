# 可选确定性超时恢复：H7

任务提交前，可在原 TaskSpec 增加：

```json
{
  "timeout_seconds": 1,
  "timeout_retry_seconds": 180,
  "max_timeout_retries": 1
}
```

`max_timeout_retries` 默认为0，因此已有任务不自动改变行为。启用须声明 `output_dir`，沿用既有独立 attempt 和报告协议。

一次 `watch` 会在以下条件同时成立时继续重试：只有一个失败任务；执行器记录实际超时（退出124和时间预算超限诊断）；现有 attempt 没用完明确额度；本次 watch 仍有时间预算。重试次数采用既有 `attempts - 1`，包括手动重试，不增加另一套计数器。新 attempt 的独立超时由 `timeout_retry_seconds` 控制；watch 的预算只约束继续观察和是否再发起重试。

科学报告失败、程序自行返回124而没有执行器超时诊断、其他进程错误、多任务失败和人工审核均不会触发恢复。成功上游仍只运行一次，旧失败证据保留。没有LLM参与这个策略，也不自动接受物理结果。

回归验收包括一次 watch 从已确认超时继续到科学审核，以及额度耗尽、科学失败和非执行器124退出时停止。服务器实测使用真实 Born→solver 链：故意将 solver 首次超时设为1秒，配置180秒/max1，再观察最终到科学审核、Born只有一个job、solver为两个attempt。
