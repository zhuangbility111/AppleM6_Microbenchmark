# analysis: reading results, making tables and plots

These scripts only read run directories; they run no tests and change no results. They use only the Python standard library.

| File | Contents |
|---|---|
| `results.py` | reads run directories, combines several invocations into one number and decides whether it can be used; all other scripts get their numbers through it |
| `summarize.py` | summary table: the headline number of every test on each tier, with multi-threaded results arranged by the number of threads; `--all` lists the range over the invocations |
| `plot.py` | draws curves of a set of runs as SVG files, among them the figures in `docs/figures/` |
