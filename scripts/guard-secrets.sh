#!/usr/bin/env bash
# PreToolUse hook for Bash and Read: the secrets guard. It keeps secret values (the
# environment, vaults and credential files) out of the agent's context.
# The rules, and how to switch the hook off, are in py/hooks.py (guard_secrets). This file only
# starts Python. Without Python 3 the hook can't read its input, and it lets the action through.
case "$0" in */*) here="${0%/*}" ;; *) here=. ;; esac
# shellcheck source=compat.sh
. "$here/compat.sh"
case "${OSTYPE:-}" in
  msys*|cygwin*|win*) [ -n "${SY_PYTHON:-}" ] || exit 0 ;;
  *) command -v python3 >/dev/null 2>&1 || exit 0 ;;
esac
python3 -I -S "$here/py/run.py" guard-secrets
