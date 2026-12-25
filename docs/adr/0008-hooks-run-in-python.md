# The tool hooks run in Python, behind bash launchers

Status: accepted. The guards and the quick verify after a commit are built. The session hooks and the tools in `bin/` still run in bash.

The rules of the tool hooks (the secrets guard, the edits guard, the PR gate, the install gate and the quick verify after a commit) are in `scripts/py/hooks.py`. They use the shared helpers in `scripts/py/sylib.py` and the command sanitizer in `scripts/py/sanitize.py`. The code uses the Python 3 standard library only, and it runs on Python 3.7 or later. Each hook keeps its file in `scripts/` (for example `scripts/guard-secrets.sh`). That file is now a short bash launcher that finds Python and starts its hook.

We chose this for three reasons:

- Claude Code runs four of these hooks for each Bash command, and one for each file read and edit. Each bash hook started perl, jq, sed and grep several times. A Python hook does all of its work in one process, and a command that can't match a rule skips that rule's regex.
- One language for the rules is easier to read and to test than bash with perl and jq inside it.
- The launchers keep the paths that the harness configs (`hooks/hooks.json`, `hooks.json`) and the installed copies name. The bash tests call the launchers, so they test the Python hooks without a change.

The cost: the hooks need python3 now, and `jq` alone is not enough. Without a Python 3 that runs, a hook lets each action through, as the bash hooks did without `jq` and python3. The session notice warns about it.

The launcher runs `python3 -I -S`, so no module from the current folder or from the user's site-packages can load in place of a Shipinetics module. `scripts/lib.sh` keeps the bash versions of the helpers for the tools that are still in bash. While both exist, `sylib.py` and `lib.sh` must give the same results.
