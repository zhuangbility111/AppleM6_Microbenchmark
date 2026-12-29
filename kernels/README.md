# kernels：HPC kernel

被解释的对象：reduction、axpy/triad、stencil、SpMV、小矩阵 GEMM。

- 手写汇编版本的目的是指令序列已知，不是最快的写法；由生成器同时导出"每段代码执行多少次"，给 `model/` 用。
- 编译器版本（`compiled.c`）是同样的 kernel 写成普通 C，用系统的 clang 和 Homebrew 的 clang 各编译一次；编译器版本和选项写在测试的 `what` 里。
- 每个 kernel 都有验证函数，`make check` 会把一次迭代的结果与普通 C 逐个比对。数据取小的 2 的幂的倍数，求和与次序无关，可以要求完全相等。
- 名字里的 `l1`、`l2`、`mem` 是数据所在的层级，对三档都成立；`l2` 的数据量取得比 S 档私有的 L2（约 1.5 MB）大；SME 的 GEMM 例外（A 为 1 MB），矩阵单元不经过那一级。
- 网格的行距、GEMM 里 C 的列距都是奇数个缓存行：行距是 2 的幂时，同一个 stencil 会慢百分之几（L1 的地址冲突）；列距是 8 KiB 时，SME 的 GEMM 在 S、P 上多花 16%（双精度）到 23%（单精度）的时间，在 E 上 2%–3%（探查，2026-12-29）。
- GEMM 至少有两个 A 的面板，也就是不会连续两次更新同一个结果块：否则读这一块要等刚写它的 store，真实的 GEMM 没有这回事。
- `unit` 用 kernel 自然的工作量单位（`element`、`point`、`nonzero`、`flop`）。

| 文件 | 内容 |
|---|---|
| `vector.gen.py` | sum、dot（不同累加器个数）、axpy、triad |
| `stencil.gen.py` | 二维 5 点、三维 7 点 Jacobi |
| `spmv.gen.py` | CSR，固定行长、随机行长；长行每次循环做两个非零元、每行 4 个部分和 |
| `gemm.gen.py` | NEON 的 8×4、8×5、8×6 微内核 |
| `smegemm.gen.py` | SME 外积的 16×16 双精度、32×32 单精度微内核；另有更深的面板，以及 C 的每列各占一页的情形 |
| `smevector.gen.py` | 流式模式下的 dot 和 triad，经 ZA 运算；triad 用普通的或非时序的 store |
| `compiled.c` | 上述 kernel 的 C 版本 |
| `data.h`、`setup.c` | 数据与验证 |
