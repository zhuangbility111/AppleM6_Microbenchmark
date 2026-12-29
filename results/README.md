# results: raw results

Every run of `core/run.py` creates a directory `<local date-time>_<model>[_<tag>]/` here with `results.jsonl` and `env.json`; section 6 of `docs/framework.md` describes the format.

- Append-only: no editing by hand, no deleting; running again creates a new directory.
- Results of trial runs and debugging do not go here; use `core/run.py --results-dir <directory outside the project>`.
- The files contain no host name, user name, serial number or absolute path.

## Commit ids

The `env.json` in every directory records the commit of the code that was measured. Before the first push to GitHub the history was tidied up once to leave out data that had been replaced (the check made while building the framework, and the first round of formal runs), which changed all commit ids. The code did not change: the code directories are identical in the old and the new commits.

| Id in `env.json` and in early records | Id in this repository | Content |
|---|---|---|
| `0ca7fee` | `d314938` | first version of the code, used for the first round (its data are not in the repository) |
| `085d266` | `ef2064a` | code of the second round; all results here that begin with `20261229-` were made with it |
