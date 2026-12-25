"""run.py <hook name>: the entry point of the hook launchers (scripts/guard-secrets.sh and the rest).

It only imports hooks.py and runs the hook. Python compiles the file that it runs on every run, but it
keeps a compiled copy of each module that it imports (in __pycache__), so the launchers run this small
file, and hooks.py loads from its compiled copy.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hooks  # noqa: E402

sys.exit(hooks.main(sys.argv))
