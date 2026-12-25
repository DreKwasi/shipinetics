# Process groups: shipinetics-instance, the verify runner in scripts/procs.py, and the instances
# session hook. Each check starts its own processes and proves that every one of them stops,
# also the child that a command started (as npm starts node).
. "$(dirname "$0")/helpers.sh"
export XDG_STATE_HOME="$scratch/state"
P="$SY/scripts/procs.py"
r="$scratch/app"; new_repo "$r"; cd "$r" || exit 1

# The tool's front end works everywhere.
out="$(shipinetics-instance --help 2>&1)"; rc=$?
eq "help exits 0" "$rc" "0"
has "help names start" "$out" "shipinetics-instance start"
out="$(shipinetics-instance list 2>&1)"
has "list with nothing running says so" "$out" "no instance is running"
out="$(shipinetics-instance stop 2>&1)"; rc=$?
eq "stop without a target is a usage error" "$rc" "2"
out="$(shipinetics-instance stop nothing-here 2>&1)"; rc=$?
eq "stop of an unknown name fails" "$rc" "1"
has "and says how to see the instances" "$out" "shipinetics-instance list"
out="$(shipinetics-instance stop --mine 2>&1)"; rc=$?
eq "stop --mine without a session id is a usage error" "$rc" "2"

if on_windows; then
  echo "  skip  process groups: these checks use POSIX process groups. CI on Linux and macOS runs them."
  done_testing; exit
fi

# alive <pid>: true while the process runs (a zombie counts as stopped)
alive() { kill -0 "$1" 2>/dev/null || return 1; case "$(ps -o stat= -p "$1" 2>/dev/null)" in Z*) return 1 ;; esac; }
# gone <pid>: wait up to 8 s for the process to stop; true if it did
gone() { local i=0; while alive "$1"; do i=$((i + 1)); [ "$i" -gt 80 ] && return 1; sleep 0.1; done; }
# pid_in <file>: the pid that a command wrote, after it wrote it
pid_in() { local i=0; while [ ! -s "$1" ]; do i=$((i + 1)); [ "$i" -gt 50 ] && break; sleep 0.1; done; cat "$1" 2>/dev/null; }
# The command of a test instance: a child process in the background (like node under npm), and a
# parent that waits. The parent's pid is in parent.pid, the child's in child.pid.
cmd() { printf "sleep 300 & echo \$! >'%s/%s-child.pid'; echo \$\$ >'%s/%s-parent.pid'; wait" "$scratch" "$1" "$scratch" "$1"; }

# An instance starts, is listed, is reused, and stops with every process in it.
out="$(CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance start web -- "$(cmd web)" 2>&1)"; rc=$?
eq "start exits 0" "$rc" "0"
has "start says how to stop it" "$out" "shipinetics-instance stop web"
child="$(pid_in "$scratch/web-child.pid")"; parent="$(pid_in "$scratch/web-parent.pid")"
if [ -n "$child" ] && alive "$child"; then ok "the instance's child runs"; else bad "the instance's child runs" "no child [$child]"; fi
out="$(CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance list 2>&1)"
has "list shows the instance" "$out" "web"
has "list says which session started it" "$out" "this session"
out="$(CLAUDE_CODE_SESSION_ID=s2 shipinetics-instance start web -- "$(cmd web2)" 2>&1)"; rc=$?
eq "a second start of the same name exits 0" "$rc" "0"
has "and reuses the running instance" "$out" "already running"
[ -e "$scratch/web2-child.pid" ] && bad "no second copy starts" "web2 ran" || ok "no second copy starts"
out="$(shipinetics-instance stop web 2>&1)"; rc=$?
eq "stop exits 0" "$rc" "0"
has "stop says what it stopped" "$out" "stopped web"
gone "$parent" && ok "stop stops the parent" || bad "stop stops the parent" "pid $parent still runs"
gone "$child" && ok "stop stops the child too" || bad "stop stops the child too" "pid $child still runs"
out="$(shipinetics-instance list 2>&1)"
has "a stopped instance is no longer listed" "$out" "no instance is running"

# --restart replaces a running instance.
CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance start api -- "$(cmd api1)" >/dev/null 2>&1
c1="$(pid_in "$scratch/api1-child.pid")"
CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance start api --restart -- "$(cmd api2)" >/dev/null 2>&1
c2="$(pid_in "$scratch/api2-child.pid")"
gone "$c1" && ok "--restart stops the old instance" || bad "--restart stops the old instance" "pid $c1 still runs"
alive "$c2" && ok "--restart starts the new one" || bad "--restart starts the new one" "no pid [$c2]"
shipinetics-instance stop api >/dev/null 2>&1; gone "$c2"

# A --ready URL that never answers: start waits, then stops the instance and shows its log.
out="$(shipinetics-instance start slow --ready http://127.0.0.1:9/ --wait 1 -- "echo booting; $(cmd slow)" 2>&1)"; rc=$?
eq "an instance that is never ready fails" "$rc" "1"
has "and the error shows its log" "$out" "booting"
c="$(pid_in "$scratch/slow-child.pid")"
gone "$c" && ok "an instance that is never ready is stopped" || bad "an instance that is never ready is stopped" "pid $c still runs"
# An instance that stops before it is ready fails with its exit code and log.
out="$(shipinetics-instance start broken --ready http://127.0.0.1:9/ --wait 30 -- "echo no such script; exit 3" 2>&1)"; rc=$?
eq "an instance that stops at once fails" "$rc" "1"
has "with its exit code" "$out" "exit 3"
has "and its log" "$out" "no such script"

# A port in use: start refuses it, and doesn't start a copy on another port.
port_file="$scratch/port"
# The holder accepts each connection and closes it, as a server does.
python3 - "$port_file" <<'PY' >/dev/null 2>&1 &
import socket, sys, time
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(16); s.settimeout(0.5)
open(sys.argv[1], "w").write(str(s.getsockname()[1]))
end = time.time() + 60
while time.time() < end:
    try:
        s.accept()[0].close()
    except OSError:
        pass
PY
holder=$!
port="$(pid_in "$port_file")"
if [ -n "$port" ]; then
  out="$(shipinetics-instance start held --port "$port" --wait 2 -- "$(cmd held)" 2>&1)"; rc=$?
  eq "start refuses a port that is in use" "$rc" "1"
  has "and says not to start a second one" "$out" "Don't start a second one"
  out="$(shipinetics-instance start held --ready "http://localhost:$port/x" --wait 2 -- "$(cmd held)" 2>&1)"; rc=$?
  eq "start finds the port in a --ready URL" "$rc" "1"
  [ -e "$scratch/held-child.pid" ] && bad "nothing starts on a used port" "held ran" || ok "nothing starts on a used port"
else
  echo "  skip  port in use: this machine doesn't let the test listen on a local port"
fi
kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null

# stop --mine and stop --all pick the instances by session and by checkout.
CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance start a1 -- "$(cmd a1)" >/dev/null 2>&1
CLAUDE_CODE_SESSION_ID=s2 shipinetics-instance start b2 -- "$(cmd b2)" >/dev/null 2>&1
ca="$(pid_in "$scratch/a1-child.pid")"; cb="$(pid_in "$scratch/b2-child.pid")"
out="$(CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance stop --mine 2>&1)"
has "--mine stops this session's instance" "$out" "stopped a1"
gone "$ca" && ok "--mine stops its processes" || bad "--mine stops its processes" "pid $ca still runs"
alive "$cb" && ok "--mine leaves another session's instance" || bad "--mine leaves another session's instance" "pid $cb stopped"
out="$(shipinetics-instance stop --all 2>&1)"
has "--all stops every instance in this checkout" "$out" "stopped b2"
gone "$cb" && ok "--all stops its processes" || bad "--all stops its processes" "pid $cb still runs"

# The verify runner: the exit code of the command, and no process left after it.
out="$(python3 -I "$P" run -- "sleep 300 & echo \$! >'$scratch/run-child.pid'; exit 3" 2>&1)"; rc=$?
eq "run returns the command's exit code" "$rc" "3"
has "run says that it stopped what the command left" "$out" "that the command left running"
c="$(pid_in "$scratch/run-child.pid")"
gone "$c" && ok "run stops the process that the command left" || bad "run stops the process that the command left" "pid $c still runs"
out="$(python3 -I "$P" run -- "echo clean" 2>&1)"; rc=$?
eq "a clean command keeps its exit code" "$rc" "0"
eq "and run adds nothing to its output" "$out" "clean"
# A command that runs too long is stopped with its children, and run exits 124.
start=$(date +%s)
out="$(python3 -I "$P" run --timeout 1 -- "sleep 300 & echo \$! >'$scratch/slow-run.pid'; wait" 2>&1)"; rc=$?
took=$(( $(date +%s) - start ))
eq "a run past its time limit exits 124" "$rc" "124"
has "and says why" "$out" "ran longer than 1 s"
c="$(pid_in "$scratch/slow-run.pid")"
gone "$c" && ok "the time limit stops the command's children" || bad "the time limit stops the command's children" "pid $c still runs"
[ "$took" -lt 20 ] && ok "the time limit stops it soon" || bad "the time limit stops it soon" "took $took s"
# A runner that was killed leaves a group; the next run stops it. The runner is killed as soon as its
# command runs, and its ps is slow, as on a busy machine: the record must be there already.
mkdir -p "$scratch/slow-ps"
printf '#!/bin/sh\nsleep 1\nexec "%s" "$@"\n' "$(command -v ps)" >"$scratch/slow-ps/ps"; chmod +x "$scratch/slow-ps/ps"
PATH="$scratch/slow-ps:$PATH" python3 -I "$P" run -- "sleep 300 & echo \$! >'$scratch/orphan.pid'; wait" >/dev/null 2>&1 &
runner=$!
c="$(pid_in "$scratch/orphan.pid")"
kill -9 "$runner" 2>/dev/null; wait "$runner" 2>/dev/null
alive "$c" && ok "a killed runner leaves its command running" || bad "a killed runner leaves its command running" "pid $c stopped"
out="$(python3 -I "$P" run -- true 2>&1)"
has "the next run says that it stopped the leftover" "$out" "an earlier verify run left running"
gone "$c" && ok "the next run stops the leftover" || bad "the next run stops the leftover" "pid $c still runs"

# The session hook: SessionStart tells another session about running instances; SessionEnd stops
# what the session started.
hook() { # hook <event> <session>: run the hook; sets OUT
  OUT="$(python3 -c 'import json, sys; print(json.dumps({"hook_event_name": sys.argv[1], "session_id": sys.argv[2], "cwd": sys.argv[3]}))' "$1" "$2" "$r" |
    bash "$SY/scripts/instances.sh")"
}
CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance start web -- "$(cmd hookweb)" >/dev/null 2>&1
c="$(pid_in "$scratch/hookweb-child.pid")"
hook SessionStart s2
has "SessionStart tells another session that an instance runs" "$OUT" "1 app instance that another session started still runs here (web)"
hook SessionStart s1
eq "SessionStart says nothing to the session that started it" "$OUT" ""
mkdir -p .shipinetics; printf 'hooks_off = instances\n' >.shipinetics/config
hook SessionStart s2
eq "hooks_off = instances turns the hook off" "$OUT" ""
hook SessionEnd s1
alive "$c" && ok "a hook that is off stops nothing" || bad "a hook that is off stops nothing" "pid $c stopped"
rm -rf .shipinetics
hook SessionEnd s2
alive "$c" && ok "SessionEnd of another session stops nothing" || bad "SessionEnd of another session stops nothing" "pid $c stopped"
hook SessionEnd s1
eq "SessionEnd prints nothing" "$OUT" ""
gone "$c" && ok "SessionEnd stops the session's instance and its children" || bad "SessionEnd stops the session's instance and its children" "pid $c still runs"

# uninstall --all stops the instances that still run, then removes their records. (HOME is the
# scratch home, so it removes nothing of this machine.)
CLAUDE_CODE_SESSION_ID=s1 shipinetics-instance start last -- "$(cmd last)" >/dev/null 2>&1
c="$(pid_in "$scratch/last-child.pid")"
out="$(shipinetics uninstall --all --dry-run 2>&1)"
has "uninstall --all --dry-run lists a running instance" "$out" "Would stop: last"
has "and the state folder" "$out" "Would remove $XDG_STATE_HOME/shipinetics"
alive "$c" && ok "--dry-run stops nothing" || bad "--dry-run stops nothing" "pid $c stopped"
shipinetics uninstall --all --yes >/dev/null 2>&1
gone "$c" && ok "uninstall --all stops the instance" || bad "uninstall --all stops the instance" "pid $c still runs"
[ -e "$XDG_STATE_HOME/shipinetics" ] && bad "uninstall --all removes the state folder" "it is still there" ||
  ok "uninstall --all removes the state folder"

done_testing
