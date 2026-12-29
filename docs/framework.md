# 框架说明

本文说明测量框架怎么工作、怎么新增测试、结果文件里有什么。

文中的实测数字均为 2026-12-29 在被测机器（`Mac18,1`，macOS 27.0）上得到，来自搭框架时的一次性探查程序（未留在项目里），未印证。它们只用来说明框架为什么这样设计。

## 1. 总体流程

```
<group>/<area>.gen.py ──core/m6gen.py──▶ build/gen/<group>/<area>.s 和 .c ─┐
<group>/*.c、*.s（手写的测试和 setup）──────────────────────────────────┼─▶ build/m6bench
core/*.c、core/*.s ─────────────────────────────────────────────────────┘

core/run.py：make ▶ make check ▶ 每档启动 5 次 m6bench ▶ results/<运行>/results.jsonl + env.json ▶ analysis/summarize.py
model/machine.py：若干次运行 ▶ 机器参数（model/machine.json）；model/predict.py：参数 + kernel 的真实代码 ▶ 预测，与实测对照
```

一个测试只是一份**声明**加一个 kernel 函数。把线程放到哪一档、怎么计时、取多少样本、怎么判定样本有效、怎么写结果，全部由 `core/` 负责，测试自己不计时。

## 2. 三档核心与线程放置

**命名。** 本项目用 macOS 的叫法（`sysctl hw.perflevelN.name`）：Super、Performance、Efficiency，记作 S、P、E。设备树里同样三档的 `cluster-type` 分别是 `P`、`M`、`E`——设备树的 `P` 是我们的 S，不要混淆。cpu 编号与档位的对应关系由 `core/platform_darwin.c` 在启动时从设备树读出，并与 `sysctl` 给出的每档核数核对，没有写死。

**macOS 没有绑核。** `thread_policy_set(THREAD_AFFINITY_POLICY)` 在这台机器上返回"不支持"。能用的手段只有 QoS 等级，加上用忙等线程占住更快的核：

| 目标档 | 测量线程的 QoS | 占位线程（user-interactive） | 实测效果 |
|---|---|---|---|
| S | user-interactive | 无 | 基本一直在 S；1.5 ms 的一次运行里约一成中途到过别的档 |
| P | utility | 2 个，占住 S | 约 97% 的运行完全在 P |
| E，`background` 模式（默认） | background | 无 | 一定在 E；但簇的频率偏低且变动（约 1–2.9 GHz），被打断得多 |
| E，`fill` 模式 | utility | 6 个，占住 S 和 P | 约四成的运行完全在 E；频率稳定在最高的 2.935 GHz |

依据：单个忙线程在 user-interactive、user-initiated、default、utility 下都落在 S，在 background 下落在 E，没有任何一个 QoS 能单独到达 P。测量线程若与占位线程同为 user-interactive，调度器会让它们轮流上 S 核，测量线程只有约三成时间在 P，所以测量线程用 utility。

放置只是"倾向"，不是保证。每一次计时运行都要事后校验（见下一节）。

## 3. 计时

结果一律以**周期数**为主（每个操作多少周期，或每周期多少操作），这样不受频率变化影响。有两个计时后端，都不需要 root。

### 3.1 `counters` 后端（默认）

macOS 内核为每个线程分档位累计指令数、周期数、用户态时间、内核态时间和能量，并通过系统调用 `thread_selfcounts` 把**调用线程自己**的计数交给非特权程序。框架用的是它的第 6 种取数方式：每个性能档位一组 `{instructions, cycles, user time, system time, energy}`，档位顺序与 `hw.perflevelN` 相同，时间单位是 Mach 时间单位（本机为 125/3 ns）。

这个调用由 `libsystem_kernel` 导出，但没有公开头文件。因此：

- **启动自检。** 每次运行先让计数器去看参考链（`core/ref_arm64.s`：每次迭代 8 个相依的 `add`，加上 `subs` 和 `b.ne`），有效性条件与正式样本相同。必须看到每次迭代 10 条指令、每个 `add` 1 个周期，否则不采信计数器：`--backend counters`（`core/run.py` 的默认）直接报错退出，`--backend auto` 改用 `refchain`。自检结果写进结果文件的 `counters_selfcheck`。
- 行为以本机实测为准；XNU 中的实现见 `docs/references/README.md` 第七节。

**一个样本**是：读时钟 → 读计数器 → 跑一次 kernel（约 1.5 ms）→ 读计数器 → 读时钟。时钟放在外面是有原因的：在 S、P 档上，忙了一毫秒之后读一次时钟，有时要花一万个周期以上，放在里面就会算进 kernel。

它只有同时满足下面三条才算有效：

1. 其它档位上的周期增量为 0，即整次运行的每一个周期都花在目标档上；
2. 内核态时间（不含读计数器自身的部分）占在核时间的比例不超过 1%（运行中处理的中断等）。在内核里只停留几十纳秒的系统调用（如 `getppid`）在 S 档会被记成用户态时间，这条看不出来；中断的停留时间以微秒计，记得准。被测 kernel 不做系统调用，所以没有影响；
3. 离核时间占墙钟时间的比例不超过 1%（被抢占）。

有效样本的周期数 = 目标档上的周期增量 − 内核态里花掉的周期（按时间比例）− 取样成本。取样成本是读两次计数器加一次调用的固定开销，启动时用很短的参考链测出（约 600–700 周期、2056 条指令，与运行长短无关），指令数同样要减。

由此得到并记录：

| 量 | 算法 |
|---|---|
| `cycles_per_op` | 上述周期数 ÷ 操作数，给出各有效样本的中位数、最小值、四分位数、最大值 |
| `ns_per_op` | 上述周期数 ÷ 频率 ÷ 操作数，中位数 |
| `freq_ghz` | 周期增量 ÷ 在核时间，中位数——运行时核心的实际频率 |
| `instr_per_iter` | 指令增量 ÷ 迭代数，取各有效样本中的最小值 |
| `ref_cycles_per_add` | 与样本交替运行的参考链，每个 `add` 的周期数，中位数 |

**旁边的参考链。** 别的进程可以在不留下任何痕迹的情况下拖慢被测线程：旁边有一个进程不停地启动子进程时（编译就是这样），E 档的一切都慢约 1%，四个时慢约 3%，而上面三条全部满足。所以每个样本之前都跑一小段参考链；它的中位数偏离 1 周期超过 0.3% 时，结果的 `status` 是 `slowed`，不能用。它只用来剔除，不用来修正，因为各种 kernel 被拖慢的程度不同。

**指令数核对。** 声明里写明了每次迭代的指令数时（生成的测试都有，见 4.3 节），框架拿各样本中最少的指令增量与它核对，允许相差 100 条，另加该样本在内核态的周期数的 4 倍（中断处理执行的指令）。不符则 `status` 为 `mismatch`，说明实际执行的循环不是声明的那个。

**为什么只看运行前后的 cpu 编号不够。** 在 S 档上实测，1.5 ms 的运行里有 12%–14% 中途到过别的档，其中至少三分之二在开始和结束时都在 S 核上。把运行拉长到 10 ms，这类运行占到一半。只有按档位分开的周期计数能把它们剔出来。

**精度。** 参考链在 P、E 档为 1.0000 周期/`add`，在 S 档为 1.0005–1.0006，与运行长短无关；S 档这 0.06% 的来源不明。单线程的核内测试按 0.1% 的系统偏差对待。

### 3.2 `refchain` 后端（后备）

不用计数器：每次 kernel 运行的前后各跑一次参考链，用 kernel 的时间除以参考链每个 `add` 的时间。样本有效的条件是三次运行的起止 cpu 都在目标档上，且前后两次参考链的结果相差不超过 2%。

它有两个弱点：中途换档再回来看不出来（见上）；并且把"一个 `add` 正好一个周期"当作前提。

保留它是为了两件事：在没有线程计数器的系统上仍能工作；以及与 `counters` 做交叉校验（`--backend refchain`）。

### 3.3 采样参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--run-ms` | 1.5 | 一次运行的目标时长，至少 0.2，迭代数自动调整。越长，中途换档和被打断的比例越高 |
| `--samples` | 25 | 每个测试要取的有效样本数 |
| `--max-spread` | 2% | 样本的四分位距、以及各次启动之间允许相差多少（相对中位数）。数据在缓存之外的测试本身有百分之几的起伏，用 5%；多线程固定用 5%；最多 10%。写在 `run` 记录里，汇总表会标明 |
| 尝试上限 | 40 × 样本数 | 超过即停止 |
| 轮数上限 | 3 | 一轮测完是 `failed`、`short`、`slowed`、`mismatch` 或 `partial` 就重测，最后一轮的结果算数。`unsteady` 不重测：反复测到样本恰好一致为止，等于从几个可能的值里挑一个 |

**预热。** 每个测试在校准和计时之前先不计时地跑一段，时长按 setup 申请的内存算：每 MiB 6 ms，最多 300 ms。理由有两个：

- 能放进缓存的数据，要在第一个样本之前就已经在缓存里。setup 刚写完、或者前一个测试用过大得多的数组时并不是这样，而且往往要走好几遍，缓存才留得住数据；这时就开始测，头几个样本量到的是内存的速度，校准也会把运行定得太短。每 MiB 6 ms 在频率最低的 E 档 `background` 模式下，也够按最慢的次序（随机、逐个相依）走两遍。
- kernel 要在它稳定下来的状态里测。S、P 档上只写不读的循环，头 0.1–0.2 秒写内存的速度约为之后的两倍。预热 0.3 秒（50 MiB 以上）之后测到的是持续下去的速度，偶尔还会跳回快的状态；更小的数组预热较短，可能正落在转变之中。两者都表现为 `unsteady` 或 `varies`。

线程中途离开过本档，数据就跟着去了别处的缓存，预热重新计时，总共不超过 3 倍；之后每有一次运行因为离开本档而作废，就再跑至多 10 ms（同样最多 3 倍）把数据带回来。多线程由整队一起跑同样长的时间，不重新计时，也不带回：不满员的一轮本来就不算数。用来制造缓存缺失的测试（`miss` 一类的窗口测试）由 setup 声明不预热。实际用掉的时间记在 `warm_ms` 里，规则写在 `run` 记录里；用不同规则测的结果不能合并。

**测试的次序。** 一个测试的结果可能受前一个测试影响（缓存里留下了什么、核处在什么状态）。如果每次启动都按同样的次序跑，这种影响每次都一样，各次启动一致也说明不了问题。所以只有第一次启动按名字排序，以后每次启动各用一个打乱的次序（由启动的序号决定，可以重现）：受次序影响的结果在各次启动之间就会不同，合并后标为 `varies`。

迭代数的校准：从 1 次开始翻倍，直到一次运行不短于 0.1 ms，再按比例放大到目标时长。扰动只会让目标档上的运行变长，所以每一步都取几次运行里最短的一次。实际时长记在结果的 `run_ms` 里；E 档 `background` 模式下簇的频率会变，它可能与目标相差几倍，不影响以周期计的结果。

一次启动里每个测试的 `status`，由重到轻：

| `status` | 含义 | 数值能不能用 |
|---|---|---|
| `failed` | 有效样本少于 5 个，或 setup 失败 | 没有 |
| `short` | 实际时长不到 0.1 ms | 不能 |
| `slowed` | 旁边的参考链偏离超过 0.3% | 不能 |
| `mismatch` | 指令数与声明不符 | 不能 |
| `partial` | 有效样本不满 | 不能当结论 |
| `unsteady` | 四分位距超过 `max_spread` | 只能看趋势，不进参数表 |
| `ok` | 以上都没有 | 见下 |

**跨次合并。** 有些测试每次启动都很稳，换一次启动却稳在另一个值上（落在档内哪个核上、内存怎么摆放、核内调度落入哪种状态）。一次启动看不出来，所以 `core/run.py` 每档启动 5 次，由 `analysis/results.py` 合并：

- 数值取各次 `ok` 结果的中位数；至少 3 次 `ok`，且最高与最低相差不超过 `max_spread`，合并后的状态才是 `ok`。
- 互不一致：`varies`。`unsteady` 的那几次若中位数或四分位数偏离合并值超过同样的限度，也算不一致：它说明这个测试还有别的值。`ok` 的次数不足 3：`few`。
- 因 `slowed`、`mismatch`、`short`、`partial`、`failed` 而不能用的那几次直接略去，这些原因与测到什么值无关。
- 只有合并后为 `ok` 的数可以当结论。汇总表、参数表和模型也会用到其它的（`unsteady` 或 `varies`），但一律标出：汇总表里带记号，参数表里算未印证，预测里带 `?`。从整条曲线读出的容量不看单个点的状态，而看各次启动读出的结果是否一致；一族测试里的最高速率直接取合并值中的最大者，不另作检查。`analysis/summarize.py --all` 会列出各次的最低、最高值，用了几次中的几次，以及落在哪些 cpu 上。
- 同一个测试在不同设置（后端、E 档模式、运行时长、窗口、预热规则）下的结果不能合并，遇到就报错。

### 3.4 一次只有一个测量

`m6bench` 启动时对 `/tmp/m6bench.lock` 加独占锁，直到进程结束；另一个 `m6bench`（包括别处的副本）会等它结束再开始。两个测量同时跑会抢核、抢共享的 L2 和内存带宽，而样本的有效性条件看不出这种干扰。锁只管测量程序，管不了编译和其它负载。

一个测试超过 900 秒没有结束，`m6bench` 报出它的名字并退出（退出码 4），免得写错的 kernel 一直占着机器。

### 3.5 多线程：`--threads`

`m6bench --tier S|P|E|A --threads 1,2,4` 让 N 个线程同时跑同一个 kernel，各有各的数据，报告整队每纳秒完成多少操作（`core/team.c`）。用时间而不用周期，因为各线程可能在时钟不同的档上。

一个样本：所有线程以小块为单位跑同一个 kernel；每个线程都跑完第一块之后才开窗，各自数窗口内完成的整块，窗口长 `--window-ms`（`m6bench` 默认 10，`core/run.py` 默认 3）；数完的线程继续跑，直到最后一个也数完。整队速率 = 各线程（块数 ÷ 自己的时间）之和。窗口要比一块长几倍：kernel 每次迭代走完 128 MiB、线程又多时，一块就要 10 ms 左右，窗口太短的话各线程数的是不同的时段，加起来会偏。

- 目标是某一档时，放置方式与单线程相同，每个线程至少 98% 的时间要在这一档上。
- 目标是 `A`（全部核心）时，线程都用 user-interactive，先占 S，再占 P，最后占 E。同优先级的线程会在快核之间轮换，所以不要求每个线程固定在一档，只记录平均每档有几个线程在跑（`threads_on`）。
- 从自己的第一块到这一轮结束，每个线程的内核态时间、离核时间都不超过 2%，否则样本作废。这样每一块被计数的工作都是在全队在场的情况下完成的。
- E 档要用 `--e-mode fill`，否则频率不定。
- 没有指令数核对，也没有旁边的参考链。

### 3.6 能耗：`--energy`

线程计数器里有核心的能量，免 root，但几毫秒才更新一次，1.5 ms 的样本读不出来。加上 `--energy`，每个 `ok` 的测试再连续跑约 200 ms，取目标档上的能量增量：

- `power_w` = 能量 ÷ 在目标档上的时间；
- `energy_pj_per_op` = 每周期的能量 × 每个操作的周期数。这样中途的中断和换档不影响结果。

它只是核心自己的能量，不含内存；SME 单元做外积的能量计入了（对照实验 13，2026-12-29），L2 是否计入未知。所以只用来比较同一档上的不同 kernel，以及数据都在 L1 内时比较各档。E 档要用 `fill` 模式，否则频率不同没有可比性。

## 4. 测试

### 4.1 声明

每个测试是一个 `struct m6_test`（`core/m6.h`）：

| 字段 | 含义 |
|---|---|
| `name` | 唯一名字，`<group>.<area>.<name>`，如 `incore.ldst.ldr_lat_rand` |
| `what` | 一句话：测的是什么 |
| `explains` | 这个数解释哪个 HPC kernel 的什么行为。`incore.*` 和 `memory.*` 必填，缺了程序拒绝启动 |
| `unit` | 一个"操作"是什么：`add`、`load`、`instr`、`double`…… |
| `metric` | 主要看哪个数：`cycles_per_op`（延迟）或 `ops_per_cycle`（速率） |
| `fn` | kernel 函数：`uint64_t fn(uint64_t iters, void *a, void *b)` |
| `ops_per_iter` | 每次迭代包含多少个被测操作 |
| `instr_per_iter` | 每次迭代执行多少条指令，含循环自身的开销；生成器自动填写。编译器生成的 kernel 不知道，填 0，不核对 |
| `param` | 扫描参数（链的条数、字节数……），不用则为 0；会传给 setup 并写入结果 |
| `setup` | 准备 `a`、`b` 的函数，不需要则为空 |
| `verify` | 检查一次迭代算出的结果是否正确的函数，没有结果可查则为空；`m6bench --verify` 和 `make check` 会运行 |
| `tiers` | 适用的档位，默认全部 |

### 4.2 命名约定

- 测试 `<group>.<area>.<name>` 一定定义在 `<group>/<area>.gen.py`（生成的）或 `<group>/<area>.c`（手写的）里。
- 名字后缀表示测法：
  - `_lat`：一条相依链，测延迟，`metric` 用 `cycles_per_op`；
  - `_ind`：互不相依的同类操作，测每周期能做多少个（即单元数），`metric` 用 `ops_per_cycle`；
  - `_ch_K`：K 条交错的相依链，用来看多累加器的 kernel 怎样随 K 变化；
  - `_fill_F`：一条相依链，每步之间夹 F 条无关的操作；
  - `add_ofW_A`：每 W 条指令里有 A 条加法，其余是 `nop`；
  - `incore.mix.*`：名字列出每组里各类操作的条数；
  - `incore.window.<资源>_<方法>_<N>`：两个长延迟操作之间放 N 条填充指令。

### 4.3 用生成器写汇编测试

汇编 kernel 的形状是固定的，由 `core/m6gen.py` 生成：

```
    <init>              只执行一次；x0 = 迭代数（至少 1），x1 = a，x2 = b
1:  <body>              被测操作
    subs x0, x0, #1
    b.ne 1b
    <fini>              只执行一次
    ret
```

写法（`incore/ldst.gen.py` 的一部分）：

```python
from m6gen import Emitter

e = Emitter(__file__)          # 由文件路径得到名字前缀 incore.ldst

e.kernel(
    "ldr_lat_rand",
    what="load-to-use latency: one chain of dependent 64-bit loads around a random ring of 509 pointers in L1",
    explains="cost per hop of dependent loads: the idx[i] -> x[idx[i]] path of SpMV and gather loops, "
             "and any pointer chasing",
    unit="load", metric="cycles_per_op", ops=8, param=509,
    body=["ldr x1, [x1]"] * 8,
    setup="incore_setup_pointer_ring",     # incore/setup.c 里的 C 函数
)

e.write()
```

规则：

- 可以随意使用的寄存器：`x1`–`x17`、`x19`–`x28` 和全部向量寄存器。框架经 `m6_call`（`core/call_arm64.s`）调用 kernel，由它替调用者保存和恢复。
- `x0` 是迭代计数，循环体里不能出现。`sp`、`x18`、`x29`、`x30` 一律不能用。
- `streaming=True` 的 kernel 整个在流式模式下运行，ZA 可用（SME）。这类 kernel 放在 `sme*.gen.py` 里，构建时用支持 SME2 的编译器汇编（Homebrew 的 LLVM；没有它就跳过这些测试）。
- 标号 `1` 已被循环占用，`init`/`body`/`fini` 里自己的局部标号用 2–9，单独占一行，循环体里每个只定义一次。
- 一行一条指令；不能写汇编伪指令，不能调用函数。生成器据此数出每次迭代的指令数（循环体加 2）写进声明，运行时与计数器核对。循环体里有分支时数不出来，要用 `instr=` 写明。
- 最内层的循环总是从 64 字节边界开始（生成器在标号 `1` 之前补 `nop`）。不对齐时，同一个短循环的速度会随它碰巧落在哪里变化一成以上。
- 循环体里有内层循环时，用 `loops=[(每次迭代执行几遍, 指令), ...]` 代替 `instr=`：生成器据此算出指令数，并把各段代码连同 `data=` 里的说明写进 `build/gen/<group>/<area>.json`，`model/predict.py` 从那里读 kernel 的真实指令序列。
- `ops` 只数被测操作。循环自身的 `subs` 和 `b.ne` 不在其中，所以循环体要长到这两条指令可以忽略；或者像 `incore.pipe.nop` 那样把它们算进去并在注释里说明。

### 4.4 手写 C 测试

HPC kernel 多半直接用 C 写（`kernels/`）。写法与生成的代码相同：

```c
#include "m6.h"

static uint64_t kernel(uint64_t iters, void *a, void *b) { /* 把循环执行 iters 次 */ }
static int setup(const struct m6_test *t, struct m6_args *args) { /* 用 m6_scratch_alloc() 准备 a、b */ }

static const struct m6_test tests[] = {
    {.name = "kernels.dot.example", .what = "...", .unit = "double", .metric = "ops_per_cycle",
     .fn = kernel, .ops_per_iter = 2048, .setup = setup},
};

static void add_tests(void) {
    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) m6_add_test(&tests[i]);
}
M6_REGISTER(add_tests);
```

把文件放进 `incore/`、`memory/` 或 `kernels/`，`make` 会自动编进去。

### 4.5 setup 与内存

- 测试用的内存一律用 `m6_scratch_alloc(bytes)` 申请：按 16 KB 对齐、已清零，当前测试结束后由框架释放。一个测试连同全部线程超过物理内存的三分之一时，`m6bench` 直接退出，免得测到的是换页。
- 数据大到每次访问都会缺失、预热没有意义时，在 setup 里调用 `m6_skip_warm_up()`。
- 已有的 setup：`m6_setup_small_buffer`（`a` = 4 KB 已初始化的内存，`core/registry.c`）、`incore_setup_pointer_ring`（`a` = `param` 个指针按随机顺序连成的环，`incore/setup.c`）。
- setup 必须是确定性的（固定种子），两次运行要走完全相同的数据。

## 5. 运行

```sh
make                         # 生成并编译
make check                   # 框架自测，三档各跑一遍，约 20 秒
build/m6bench --list         # 列出所有测试的声明（JSON，每行一个）
build/m6bench --tier P --filter 'incore.ldst.*'      # 直接跑一档，结果打到标准输出
core/run.py [--tiers SPE] [--filter GLOB] [--repeats N] [--samples N] [--run-ms MS] [--max-spread X]
            [--backend auto|counters|refchain] [--e-mode background|fill]
            [--threads 1,2,4 [--window-ms MS]]                # 多线程，--tiers 可含 A
            [--energy]                                        # 另测每个操作的能耗
            [--tag 标签] [--results-dir 目录]
analysis/summarize.py [--all] [运行目录 ...]          # 默认汇总 results/ 下最新的一次
model/machine.py 运行目录 ...                         # 机器参数表，写 model/machine.json
model/predict.py 运行目录 ...                         # 用参数预测手写 kernel，与实测对照
```

`core/run.py` 是正式跑测试的入口：它先 `make`，再对每一档调用一次 `m6bench`，把环境信息和结果写进同一个目录，最后打印汇总表。在电池供电或低电量模式下它会给出警告。

写进 `results/` 的运行是正式运行，`core/run.py` 要求代码已提交、没有改动（`docs/` 和 `results/` 除外），从头重新编译，并先跑 `make check`；两者有一个不满足就不运行。试跑、调试时用 `--results-dir` 把结果写到项目之外，不受这两条限制。

`m6bench` 的退出码：0 全部测试为 `ok` 或 `unsteady`；1 有测试是其它状态；2 用法或启动阶段出错；3 机器上没有所要的档位；4 有测试没有结束。

**框架自测 `make check`**（`check/`）检查答案事先已知的事：

- 统计函数；生成器拒绝什么、数出多少条指令、写出什么；汇总脚本的标记；会算出结果的 kernel 与普通 C 的结果一致。
- 在每一档上：参考链和已知代价的 kernel 经两个后端都得到应有的周期数；运行时长合乎目标；太短的运行不被接受；能放进 L2 的数据从第一个样本起就是热的；指令数声明错一条会被发现；会睡眠的、大部分时间在内核里的、中途去过别的档的 kernel 拿不到有效样本；旁边有进程不停启动子进程时，E 档的结果不被接受。

## 6. 结果文件

每次 `core/run.py` 生成一个目录 `results/<本地日期-时间>_<机型>[_<标签>]/`，其中：

**`results.jsonl`**，每行一个 JSON 对象。`m6bench` 每启动一次先写一条 `run` 记录，随后按跑的次序每个测试一条 `result` 记录；`invocation` 是第几次启动。

`run` 记录：

| 字段 | 含义 |
|---|---|
| `schema` | 格式版本，现为 2（1：没有 `invocation`、参考链和取样成本，`status` 只有 `ok`/`partial`/`failed`） |
| `run_id`、`invocation` | 运行目录名；这是第几次启动 |
| `started_utc` | 这一档开始的时间 |
| `chip`、`model`、`os_version`、`os_build` | 机器与系统 |
| `tier`、`tier_name` | 目标档位 |
| `tier_cpus` | 每一档有哪些 cpu 编号 |
| `qos`、`spinners`、`e_mode` | 放置方式（见第 2 节） |
| `warmup_cpus` | 预热 400 ms 期间线程出现在各 cpu 上的次数 |
| `backend` | `counters` 或 `refchain` |
| `mode` | `single` 或 `team`（多线程，见 3.5） |
| `counters_selfcheck` | 计数器自检看到的 `cycles_per_add`、`instr_per_iter`，以及取样成本 `sampling_cycles`、`sampling_instructions`；计数器不可用时为 `null` |
| `samples`、`run_ms` | 采样参数 |
| `max_system_share`、`max_offcpu_share`、`max_slowdown`、`max_spread` | 有效性阈值，见 3.1、3.3 |
| `warm_ms_per_mib`、`warm_ms_max` | 预热的规则，见 3.3 |
| `window_ms`、`max_away_share` | 多线程的计数窗口，和允许不在目标档上的时间比例 |
| `ref_tolerance` | `refchain` 后端的阈值 |

`result` 记录：

| 字段 | 含义 |
|---|---|
| `test`、`what`、`explains`、`unit`、`metric`、`ops_per_iter`、`param` | 测试声明的副本 |
| `instr_declared` | 声明的每次迭代指令数，未声明时为 `null` |
| `tier`、`backend`、`run_id`、`invocation`、`schema` | 同上 |
| `status` | 见 3.3 |
| `rounds` | 测了几轮；数值是最后一轮的 |
| `iters` | 每次运行的迭代数 |
| `samples`、`attempts` | 有效样本数、总运行次数 |
| `rejected_tier` | 因不完全在目标档上而剔除的运行数 |
| `rejected_disturbed` | 因受扰动而剔除的运行数（`counters`：内核态或离核时间超限；`refchain`：前后参考不一致） |
| `cycles_per_op` | `{median, min, q1, q3, max}`；没有有效样本时为 `null` |
| `ops_per_cycle` | 中位数的倒数 |
| `ns_per_op`、`freq_ghz` | 见 3.1 |
| `warm_ms` | 第一次计时之前实际跑了多久，见 3.3；没有这个字段的运行没有做这种预热 |
| `run_ms` | 有效样本的在核时长，中位数 |
| `instr_per_iter`、`system_share`、`offcpu_share` | 仅 `counters` 后端，否则为 `null`；后两个是有效样本的中位数 |
| `ref_cycles_per_add` | 见 3.1 |
| `power_w`、`energy_pj_per_op`、`energy_ghz` | 见 3.6；`energy_ghz` 是测能耗那一段的平均频率，每周期的能量随它上升。没有测时为 `null` |
| `cpus` | 有效样本开始时所在的 cpu 及次数 |
| `raw_cycles_per_op` | 每个有效样本的值，按采样顺序 |

`team` 记录（多线程）：声明的副本、`tier`（`A` 为全部核心）、`threads`、`threads_on`（每档平均有几个线程在跑）、`status`、`iters`（每块的迭代数）、`samples`、`attempts`、`rejected_tier`、`rejected_disturbed`、`warm_ms`、`ops_per_ns`（整队速率的统计）、`freq_ghz`（每档的平均频率）、`raw_ops_per_ns`。

**`env.json`**：芯片、机型、系统与内核版本、内存与页大小、各档缓存大小、电源与低电量模式、温控状态、开始时的负载、编译器与 Python 版本、git 提交号与会影响数字的文件是否有未提交改动、每档启动几次、传给 `m6bench` 的参数、每次启动的档位和退出码。

关于结果文件的规定：

- 不记录主机名、用户名、序列号和绝对路径。
- 已生成的运行目录只增不改；重跑就产生新的目录。
- 字段的含义一旦改变，就把 `core/core.h` 里的 `M6_SCHEMA` 加一，并更新本节。

## 7. 新增一个测试的步骤

1. 确认它在范围内：`incore`、`memory` 的测试要能写出 `explains`。
2. 生成式的写进 `<group>/<area>.gen.py`，手写的写进 `<group>/<area>.c`；需要准备数据就在该组的 `setup.c` 里加 setup 函数。
3. `make && build/m6bench --list`，确认声明无误。
4. 先试跑：`core/run.py --filter '<名字>' --tag trial --results-dir <项目外的目录>`。`status` 应当是 `ok`；数值不合预期就先查测试本身。
5. 代码 review 通过并提交之后，正式跑一次进 `results/`。

## 8. 现有限制

- cache miss、分支误预测等 PMU 事件需要私有的 kpc 接口和 root，没有接入。
- 以时间为单位的指标（`ns_per_op`，以及将来的 GB/s）取决于频率。E 档在 `background` 模式下频率不定，这类指标要用 `fill` 模式测。
- 迭代数是按墙钟时间调的；一次迭代本身就远超 1.5 ms 的 kernel 会以 1 次迭代运行，中途换档的比例随之升高。
