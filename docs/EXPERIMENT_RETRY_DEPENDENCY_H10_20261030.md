# H10：重试后连接直接下游的输入

原局部重试把失败任务放入新的 attempt 输出目录。对于有真实数据依赖的 `boundary → grid`，只改 boundary 自己的路径会让 grid 仍读取首次失败输出。H10 修补这个连接。

重试时，沿用既有完整路径重定位规则，只更新**尚未提交的直接下游**的 argv 和 env 中指向旧 output_dir 的明确路径。下游 cwd、输出目录和报告位置不变；任意文本内的路径片段不替换。已经提交的下游仍不允许这种局部重试；没有引入缓存失效或重新计算已完成下游的框架。

`retry_history.downstream_inputs_relocated` 记录哪些任务的输入参数被移动。科学输入的来源仍是同一个已声明依赖任务，只是取它通过验证的新 attempt。其他真实输入依赖也应明确列入 `depends_on`。

回归测试刻意让 boundary 第一次在超时前留下一个格式正确、但数据尚不正确的 report；attempt2 才产生正确 seed。grid 通过 argv 读新 report，并通过 env 读对应 work 数据，实际计算后才能通过。测试同时检查旧报告保留、Born 只提交一次且 mtime 不变、grid 输出路径不变。这是控制与文件数据流测试，不是物理验证。

建议真实验收：生成 extended 计划，将 boundary 首次预算设为1秒并配置一次1800秒超时恢复；保持其他科学设置不变。一条 watch 应在 boundary attempt2 通过后才提交 grid，grid 报告的 seed_report 应指向该 attempt2，ew_born 与 one_loop 各只有一个 job。最终仍停在科学审核点，物理结论沿用每项探针的实际报告范围。
