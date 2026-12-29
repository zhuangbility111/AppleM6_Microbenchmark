# check: self-check of the framework

`make check` checks things whose answer is known beforehand, once on each of the three tiers; `core/run.py` runs it automatically before every formal run. For what is checked, see `docs/framework.md`, section 5.

| File | Contents |
|---|---|
| `m6check.c`, `kernels.s` | the measurement core: kernels of known cost, and disturbances that must be rejected |
| `test_m6gen.py` | rules and output of the assembly generator |
| `test_summarize.py` | combining and summarizing results |
| `test_model.py` | the model: simulation of the rows of SpMV, classification and counting of instructions |
