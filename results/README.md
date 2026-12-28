# results：原始结果

每次 `core/run.py` 在这里生成一个目录 `<本地日期-时间>_<机型>[_<标签>]/`，里面是 `results.jsonl` 和 `env.json`，格式见 `docs/framework.md` 第 6 节。

- 只增不改：不手工编辑，不删除；重跑就产生新的目录。
- 试跑和调试的结果不放这里，用 `core/run.py --results-dir <项目外的目录>`。
- 文件里不含主机名、用户名、序列号和绝对路径。
