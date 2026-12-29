# model: prediction and comparison

The model uses the parameters measured in `incore/` and `memory/` to predict the results of the hand-written versions in `kernels/`, and then compares the predictions with the measurements.

| File | Contents |
|---|---|
| `machine.py` | extracts the machine parameters of each tier from several runs; a parameter counts as corroborated only if two independent methods agree; writes `machine.json` |
| `machine.json` | the parameter table, stating which runs it comes from and what each method gives |
| `predict.py` | reads the real instruction sequence of the kernels and the parameters, computes the predictions, lists them beside the measurements and states what limits each kernel; writes `comparison.json` |

- Input may come only from run directories; no numbers are copied by hand. The model contains no coefficient that was fitted to the kernels.
- For each kind of resource (places in the pipeline, units of each kind, accumulators, ...), the demand of the whole kernel is added up and divided by the rate of that resource; the largest term is taken. When the data lies outside L1, two more terms enter this maximum: the time of the loads plus the extra time for every cache line read or written, and the time to move all the data at the bandwidth of each level. For details, see the description at the top of `predict.py`.
- In SpMV every row is a chain of FMAs. How far neighboring rows can overlap is determined by a small simulation (`row_time`), whose input again consists only of measured capacities.
- If a parameter on which a prediction rests is uncorroborated or not steady, the prediction is marked `?`.
- When a prediction does not match the measurement, record it in `docs/notes/`; do not tune parameters to make it fit.
