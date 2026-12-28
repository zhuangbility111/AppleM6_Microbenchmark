# incore：核内参数

测单个核心内部的参数：管线宽度、各类执行单元的个数、指令延迟、每周期 load/store 数、乱序窗口、SME 单元。数据都放在 L1 内（窗口测试的缓存缺失除外），结果以周期为单位。

- 测试名以 `incore.` 开头，`incore.<area>.*` 定义在 `<area>.gen.py` 里；setup 函数放在 `setup.c`。
- 每个测试必须写 `explains`：它解释哪个 HPC kernel 的什么行为。写不出来的不放进来。
- 写法和命名后缀见 `docs/framework.md` 第 4 节。

| 文件 | 内容 |
|---|---|
| `pipe.gen.py` | 管线宽度 |
| `int.gen.py` | 整数运算的延迟与每周期条数；掺 `nop` 的变体 |
| `branch.gen.py` | N 条指令的循环每次迭代多少周期；误预测的代价；内层循环结束一次的代价，行长固定或随机 |
| `ldst.gen.py` | 各种 load/store 的每周期条数，按地址间距和并行数组数的变化；load-to-use、store-to-load 延迟 |
| `fp.gen.py` | 标量浮点与 NEON 的延迟与每周期条数；K 个累加器；链上夹无关操作时的延迟 |
| `mix.gen.py` | 两三类操作混在一起每周期能做多少，看它们是否共用单元 |
| `window.gen.py` | 乱序窗口：同时在途的指令数（重排缓冲只能得到下界）、寄存器、调度器、load/store 队列的容量，多数用两种方法；首尾相接的 FMA 链 |
| `sme.gen.py` | SME：进出流式模式、外积、512 位向量、ZA 读写、与核心之间的往返 |
| `setup.c` | 随机环、小缓冲、行长序列 |
