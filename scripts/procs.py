#!/usr/bin/env python3
"""procs.py: the process trees that Shipinetics starts, and how they stop.

Shipinetics starts two kinds of process tree that can outlive the command that started them:
  verify    the project's checks (shipinetics-verify, and the quick verify after each commit)
  instance  an app instance that an agent starts with shipinetics-instance (a dev server)
Each tree runs in its own process group (its own session on macOS and Linux). One signal to the
group stops every process in it: npm and the node server that it started, a test runner and its
workers, Playwright and its browser. Stopping only the first process (npm) leaves node running.

A record of each group is kept in ${XDG_STATE_HOME:-~/.local/state}/shipinetics/procs, so a later
call can stop what an earlier one left: the session-end hook stops the groups that its session
started, and each verify run stops the verify groups whose runner was killed.

Usage:
  procs.py run [--name N] [--timeout S] -- <command...>
      Run the command in a new group, wait for it, then stop every process that it left running.
      With --timeout, stop the whole group after S seconds (exit 124). Exit code: the command's.
  procs.py instance start <name> [--port P] [--ready URL] [--wait S] [--restart] -- <command...>
  procs.py instance stop <name> | --mine | --all | --everywhere | --session ID [--detach]
  procs.py instance list [--everywhere]
  procs.py notice [--cwd DIR] [--session ID]
      One line about instances in this checkout that other sessions started, or nothing.
shipinetics-instance runs "procs.py instance". Only the standard library is used.
"""

import argparse
import hashlib
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

WINDOWS = os.name == "nt"
TIMEOUT_EXIT = 124
SESSION = os.environ.get("CLAUDE_CODE_SESSION_ID", "")


def say(msg):
    print("shipinetics-instance: " + msg)


def warn(msg, prog="procs"):
    print("%s: %s" % (prog, msg), file=sys.stderr)


# ---------------------------------------------------------------- state

def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    d = os.path.join(base, "shipinetics", "procs")
    os.makedirs(d, exist_ok=True)
    return d


def read_record(path):
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) and isinstance(rec.get("pgid"), int) else None
    except (OSError, ValueError):
        return None


def write_record(path, rec):
    tmp = path + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f)
    os.replace(tmp, path)


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def records(prefix):
    d = state_dir()
    for name in sorted(os.listdir(d)):
        if name.startswith(prefix) and name.endswith(".json"):
            path = os.path.join(d, name)
            rec = read_record(path)
            if rec is None:
                remove(path)
            else:
                yield path, rec


def checkout(cwd):
    """The top of the git checkout that holds cwd, else cwd. Instances belong to a checkout."""
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
        top = out.stdout.strip()
        if out.returncode == 0 and top:
            return os.path.realpath(top)
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.realpath(cwd)


# ---------------------------------------------------------------- processes

def start_sig(pid):
    """A text that is the same for the life of one process, to catch a PID that the system reused."""
    if WINDOWS:
        return _win_created(pid)
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _win_created(pid):
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            t = [wintypes.FILETIME() for _ in range(4)]
            if not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
                return ""
            return "%d" % ((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime)
        finally:
            k.CloseHandle(h)
    except Exception:  # noqa: BLE001 - no ctypes, or an old Windows: no signature
        return ""


def pid_alive(pid):
    if WINDOWS:
        return bool(_win_created(pid))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def group_alive(pgid):
    """True while any process is in the group (the first process may have ended already)."""
    if WINDOWS:
        return pid_alive(pgid)
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def group_size(pgid):
    """How many live processes are in the group, or None when ps can't tell."""
    if WINDOWS:
        return None
    try:
        out = subprocess.run(["ps", "-A", "-o", "pgid=,stat="], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    n = 0
    for line in out.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == str(pgid) and not parts[1].startswith("Z"):
            n += 1
    return n


def stop_group(pgid, grace=10.0, child=None):
    """Stop every process in the group: TERM, then KILL after grace seconds. Returns how many
    processes were in it: 0 when none was left, -1 when ps can't count them. child: the group's
    first process when this process started it, so that it is reaped (a zombie counts as alive)."""
    if child is not None:
        child.poll()
    if not group_alive(pgid):
        return 0
    n = group_size(pgid)
    n = -1 if not n else n
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pgid), "/T", "/F"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        return n
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return 0
    deadline = time.time() + grace
    while time.time() < deadline:
        if child is not None:
            child.poll()
        if not group_alive(pgid):
            return n
        time.sleep(0.1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return n


def still_ours(rec):
    """False when the group is gone, or when its PID now belongs to another process."""
    pgid = rec["pgid"]
    if pid_alive(pgid):
        sig = start_sig(pgid)
        return not (rec.get("sig") and sig and sig != rec["sig"])
    # The first process ended. While the group has members, no new process can take its number.
    return group_alive(pgid)


def stop_record(path, rec, grace=10.0, child=None):
    n = stop_group(rec["pgid"], grace, child) if still_ours(rec) else 0
    remove(path)
    return n


def spawn(command, cwd, stdout, stderr):
    kw = {"cwd": cwd, "stdin": subprocess.DEVNULL, "stdout": stdout, "stderr": stderr}
    if WINDOWS:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = True
    if len(command) == 1:
        command = ["sh", "-c", command[0]]
    return subprocess.Popen(command, **kw)


def stopped(name, n):
    if n == 0:
        return "%s had already stopped." % name
    if n < 0:
        return "stopped %s and every process in it." % name
    return "stopped %s (%d process%s)." % (name, n, "" if n == 1 else "es")


def processes(n):
    return "the processes" if n < 0 else "%d process%s" % (n, "" if n == 1 else "es")


def short(command):
    text = command[0] if len(command) == 1 else " ".join(shlex.quote(c) for c in command)
    return text if len(text) <= 200 else text[:197] + "..."


# ---------------------------------------------------------------- run (verify)

def reap_orphans():
    """Stop the verify groups whose runner is gone: something killed the runner before it could."""
    stopped = 0
    for path, rec in records("run-"):
        runner = rec.get("runner")
        if isinstance(runner, int) and pid_alive(runner):
            sig = start_sig(runner)
            if not (rec.get("runner_sig") and sig and sig != rec["runner_sig"]):
                continue
        stopped += stop_record(path, rec, grace=5.0)
    return stopped


def cmd_run(args):
    if not args.command:
        warn("run needs a command after --")
        return 2
    left = reap_orphans()
    if left:
        warn("stopped %s that an earlier verify run left running" % processes(left))
    # Everything slow comes before the command starts or after its record is written. A runner that is
    # killed before it writes the record leaves processes that no later run can find.
    procs = state_dir()
    rec = {"kind": "verify", "name": args.name, "sig": "", "runner": os.getpid(),
           "runner_sig": start_sig(os.getpid()), "session": SESSION,
           "cwd": os.path.realpath(args.cwd or os.getcwd()), "command": short(args.command)}
    try:
        p = spawn(args.command, args.cwd or None, None, None)
    except OSError as e:
        warn("can't start the command: %s" % e)
        return 127
    path = os.path.join(procs, "run-%d.json" % p.pid)
    rec.update(pgid=p.pid, started=int(time.time()))
    write_record(path, rec)
    rec["sig"] = start_sig(p.pid)
    write_record(path, rec)

    def on_signal(signum, _frame):
        stop_group(p.pid, grace=5.0, child=p)
        remove(path)
        sys.exit(128 + signum)

    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)

    parent = os.getppid()
    started = time.time()
    rc = None
    while rc is None:
        try:
            rc = p.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            if args.timeout and time.time() - started > args.timeout:
                stop_group(p.pid, grace=5.0, child=p)
                p.wait()
                warn("the command ran longer than %d s, so it was stopped, with every process that it started"
                     % args.timeout)
                rc = TIMEOUT_EXIT
            elif os.getppid() != parent:
                # Whatever started this run is gone (a hook or a tool call that was killed).
                stop_group(p.pid, grace=5.0, child=p)
                p.wait()
                rc = 129
    left = stop_group(p.pid, grace=3.0)
    if left:
        warn("stopped %s that the command left running" % processes(left))
    remove(path)
    return rc


# ---------------------------------------------------------------- instances

def instance_path(root, name):
    key = hashlib.sha1((root + "\0" + name).encode("utf-8")).hexdigest()[:16]
    return os.path.join(state_dir(), "instance-%s.json" % key)


def port_open(port):
    """True if something listens on the port on this machine. A connection that times out counts:
    a server that is busy, or whose queue of new connections is full, still holds the port."""
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except socket.timeout:
            return True
        except OSError:
            continue
    return False


def local_port(url):
    """The port of a URL on this machine, or None."""
    try:
        u = urllib.parse.urlsplit(url)
        if u.hostname not in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return None
        return u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        return None


def ready(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (OSError, ValueError):
        return False


def tail(path, n=20):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def describe(rec):
    bits = ["pid %d" % rec["pgid"]]
    if rec.get("url"):
        bits.append(rec["url"])
    bits.append("log " + rec.get("log", "?"))
    return "%s (%s)" % (rec.get("name", "?"), ", ".join(bits))


def inst_start(args):
    if not args.command:
        warn("start needs a command after --", "shipinetics-instance")
        return 2
    root = checkout(os.getcwd())
    path = instance_path(root, args.name)
    rec = read_record(path)
    if rec and still_ours(rec):
        if not args.restart:
            say("%s is already running: %s. Reuse it after the doctor check passes, or start it again "
                "with --restart." % (args.name, describe(rec)))
            return 0
        stop_record(path, rec)
    elif rec:
        remove(path)
    url = args.ready or ("http://localhost:%d/" % args.port if args.port else "")
    port = args.port or local_port(url)
    if port and port_open(port):
        warn("port %d is in use, and shipinetics-instance didn't start what listens there. Reuse that "
             "instance if the doctor check passes, or ask the user to stop it. Don't start a second one "
             "on another port." % port, "shipinetics-instance")
        return 1
    log = path[:-len(".json")] + ".log"
    with open(log, "w", encoding="utf-8") as out:
        try:
            p = spawn(args.command, root, out, subprocess.STDOUT)
        except OSError as e:
            warn("can't start the command: %s" % e, "shipinetics-instance")
            return 1
    rec = {"kind": "instance", "name": args.name, "root": root, "pgid": p.pid, "sig": start_sig(p.pid),
           "session": SESSION, "command": short(args.command), "log": log, "url": url,
           "started": int(time.time())}
    write_record(path, rec)
    if url:
        deadline = time.time() + args.wait
        while not ready(url):
            if p.poll() is not None and not group_alive(p.pid):
                remove(path)
                warn("%s stopped before it was ready (exit %s). Last lines of its log (%s):\n%s"
                     % (args.name, p.returncode, log, tail(log)), "shipinetics-instance")
                return 1
            if time.time() > deadline:
                stop_record(path, rec, child=p)
                warn("%s wasn't ready at %s after %d s, so it was stopped. Last lines of its log (%s):\n%s"
                     % (args.name, url, args.wait, log, tail(log)), "shipinetics-instance")
                return 1
            time.sleep(1)
    say("started %s. Stop it with: shipinetics-instance stop %s" % (describe(rec), args.name))
    return 0


def detach(argv):
    """Run this script again with argv, away from the caller, and return at once. The session-end
    hook has a short time limit, and stopping a group can take seconds."""
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if WINDOWS:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__)] + argv, **kw)


def inst_stop(args):
    if args.detach:
        detach([a for a in sys.argv[1:] if a != "--detach"])
        return 0
    root = checkout(os.getcwd())
    if args.name:
        path = instance_path(root, args.name)
        rec = read_record(path)
        if not rec:
            warn("no instance named %s in %s. See shipinetics-instance list." % (args.name, root),
                 "shipinetics-instance")
            return 1
        say(stopped(args.name, stop_record(path, rec)))
        return 0
    if args.mine and not SESSION:
        warn("--mine needs CLAUDE_CODE_SESSION_ID, which isn't set. Name the instance instead.",
             "shipinetics-instance")
        return 2
    picked = []
    for path, rec in list(records("instance-")) + list(records("run-")):
        if args.session is not None:
            hit = rec.get("session") == args.session and args.session != ""
            if rec.get("kind") == "verify" and hit:
                runner = rec.get("runner")
                hit = not (isinstance(runner, int) and pid_alive(runner))  # a live run stops itself
        elif rec.get("kind") != "instance":
            hit = False
        elif args.everywhere:
            hit = True
        else:
            hit = rec.get("root") == root and (args.all or rec.get("session") == SESSION)
        if hit:
            picked.append((path, rec))
    for path, rec in picked:
        n = stop_record(path, rec)
        if rec.get("kind") == "instance" and args.session is None:
            say(stopped(rec.get("name", "?"), n))
    if not picked and args.session is None:
        say("no instance to stop.")
    return 0


def inst_list(args):
    root = checkout(os.getcwd())
    rows = []
    for path, rec in records("instance-"):
        if not still_ours(rec):
            remove(path)
            continue
        if args.everywhere or rec.get("root") == root:
            rows.append(rec)
    if not rows:
        say("no instance is running%s." % ("" if args.everywhere else " in " + root))
        return 0
    now = int(time.time())
    for rec in rows:
        who = "this session" if SESSION and rec.get("session") == SESSION else "another session"
        mins = max(0, now - int(rec.get("started", now))) // 60
        where = "" if not args.everywhere else "  " + rec.get("root", "?")
        print("%-16s pid %-7d %-28s up %d min, %s%s\n  %s" % (rec.get("name"), rec["pgid"], rec.get("url") or "-",
                                                             mins, who, where, rec.get("command", "")))
    return 0


def cmd_notice(args):
    root = checkout(args.cwd or os.getcwd())
    names = []
    for path, rec in records("instance-"):
        if rec.get("root") != root or (args.session and rec.get("session") == args.session):
            continue
        if still_ours(rec):
            names.append(rec.get("name", "?"))
        else:
            remove(path)
    if names:
        print("shipinetics: %d app instance%s that another session started still run%s here (%s). Reuse %s "
              "after the doctor check passes, or stop %s with: shipinetics-instance stop --all"
              % (len(names), "" if len(names) == 1 else "s", "s" if len(names) == 1 else "", ", ".join(names),
                 "it" if len(names) == 1 else "them", "it" if len(names) == 1 else "them"))
    return 0


# ---------------------------------------------------------------- main

def main(argv):
    ap = argparse.ArgumentParser(prog="procs.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--name", default="verify")
    r.add_argument("--timeout", type=int, default=0)
    r.add_argument("--cwd")
    i = sub.add_parser("instance", prog="shipinetics-instance")
    isub = i.add_subparsers(dest="action")
    s = isub.add_parser("start", prog="shipinetics-instance start")
    s.add_argument("name")
    s.add_argument("--port", type=int)
    s.add_argument("--ready", help="a URL that answers when the instance is ready")
    s.add_argument("--wait", type=int, default=120, help="seconds to wait for --ready (default 120)")
    s.add_argument("--restart", action="store_true")
    t = isub.add_parser("stop", prog="shipinetics-instance stop")
    t.add_argument("name", nargs="?")
    g = t.add_mutually_exclusive_group()
    g.add_argument("--mine", action="store_true", help="the instances that this session started")
    g.add_argument("--all", action="store_true", help="every instance in this checkout")
    g.add_argument("--everywhere", action="store_true", help="every instance in every checkout")
    g.add_argument("--session", help="every group that this session started (the session-end hook)")
    t.add_argument("--detach", action="store_true")
    li = isub.add_parser("list", prog="shipinetics-instance list")
    li.add_argument("--everywhere", action="store_true")
    n = sub.add_parser("notice")
    n.add_argument("--cwd")
    n.add_argument("--session", default="")
    # The command is everything after the first "--". Split it off before argparse, so the options
    # can come before or after the name, and the command's own options stay the command's.
    command = []
    if "--" in argv:
        i_sep = argv.index("--")
        argv, command = argv[:i_sep], argv[i_sep + 1:]
    args = ap.parse_args(argv)
    args.command = command
    if args.cmd == "run":
        return cmd_run(args)
    if args.cmd == "notice":
        return cmd_notice(args)
    if args.cmd == "instance":
        if args.action == "start":
            return inst_start(args)
        if args.action == "stop":
            if not (args.name or args.mine or args.all or args.everywhere or args.session is not None):
                i.error("stop needs a name, --mine, --all, --everywhere or --session")
            return inst_stop(args)
        if args.action == "list":
            return inst_list(args)
        i.print_help()
        return 2
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
