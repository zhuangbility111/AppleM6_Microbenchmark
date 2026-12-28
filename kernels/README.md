# kernels：HPC kernel

被解释的对象：reduction、axpy/triad、stencil、SpMV、小矩阵 GEMM。

- 手写汇编版本的目的是指令序列已知，不是最快的写法；由生成器同时导出"每段代码执行多少次"，给 `model/` 用。
- 编译器版本（`compiled.c`）是同样的 kernel 写成普通 C，用系统的 clang 和 Homebrew 的 clang 各编译一次；编译器版本和选项写在测试的 `what` 里。
- 每个 kernel 都有验证函数，`make check` 会把一次迭代的结果与普通 C 逐个比对。数据取小的 2 的幂的倍数，求和与次序无关，可以要求完全相等。
- 名字里的 `l1`、`l2`、`mem` 是数据所在的层级，对三档都成立；`l2` 的数据量取得比 S 档私有的 L2（约 1.5 MB）大。
- 网格的行距是奇数个缓存行：行距是 2 的幂时，同一个 kernel 会慢百分之几（L1 的地址冲突）。
- `unit` 用 kernel 自然的工作量单位（`element`、`point`、`nonzero`、`flop`）。

| 文件 | 内容 |
|---|---|
| `vector.gen.py` | sum、dot（不同累加器个数）、axpy、triad |
| `stencil.gen.py` | 二维 5 点、三维 7 点 Jacobi |
| `spmv.gen.py` | CSR，固定行长、随机行长、每行 4 个部分和 |
| `gemm.gen.py` | NEON 的 8×4、8×5、8×6 微内核 |
| `smegemm.gen.py` | SME 外积的 16×16 双精度、32×32 单精度微内核 |
| `smevector.gen.py` | 流式模式下的 dot 和 triad，经 ZA 运算 |
| `compiled.c` | 上述 kernel 的 C 版本 |
| `data.h`、`setup.c` | 数据与验证 |
