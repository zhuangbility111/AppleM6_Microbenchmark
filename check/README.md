# check：框架自测

`make check` 检查答案事先已知的事，三档各跑一遍；`core/run.py` 在每次正式运行前自动运行它。检查了什么见 `docs/framework.md` 第 5 节。

| 文件 | 内容 |
|---|---|
| `m6check.c`、`kernels.s` | 测量核心：已知代价的 kernel、必须被剔除的干扰 |
| `test_m6gen.py` | 汇编生成器的规则与输出 |
| `test_summarize.py` | 结果的合并与汇总 |
| `test_model.py` | 模型：SpMV 行的模拟、指令的归类与计数 |
