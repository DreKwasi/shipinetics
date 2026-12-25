"""sylib: shared helpers for the Python hooks and tools of Shipinetics (the port of scripts/lib.sh).

Standard library only, Python 3.7 or later. The launchers run it as `python3 -I -S`, so nothing from
the user's site-packages or the current folder can load in its place. Modules that cost time to
import (subprocess, shutil, hashlib, tempfile) load only in the functions that need them, because the
hooks run on every tool call.

A project's settings live in .shipinetics/config as "key = value" lines. "#" starts a comment. The
functions that also exist in lib.sh (as sy_<name>) behave as the bash ones do. The bash tests check both.
"""

import json
import os
import re
import sys

DIR_NAME = ".shipinetics"
WINDOWS = os.name == "nt"

KEYS = ("worksheets_dir feedback_file systems_dir conventions_file testing_guide_file test_index_file "
        "tools_index_file queue_file evidence_dir evidence_upload_cmd personas_dir verify_cmd verify_quick_cmd "
        "packages package_verify_cmd package_verify_quick_cmd worksheet_new_cmd worksheet_tag_cmd "
        "package_worksheets_dir tag_prefix secrets_runner vault infisical_args env_safe_names launch bench_cmd "
        "package_bench_cmd harness_repo hooks_off companions_skip security_audit_every queue_push").split()

DEFAULTS = {
    "worksheets_dir": "docs/worksheets",
    "feedback_file": "docs/agent-feedback.md",
    "systems_dir": "docs/systems",
    "conventions_file": "docs/conventions.md",
    "testing_guide_file": "docs/testing/how-to-write-tests.md",
    "test_index_file": "docs/testing/test-index.md",
    "tools_index_file": "docs/tools.md",
    "queue_file": "TODOS.md",
    "evidence_dir": "docs/evidence",
    "personas_dir": "docs/review/personas",
    "verify_cmd": "bin/verify",
    "tag_prefix": "ws/",
    "secrets_runner": "bin/with-secrets",
    "launch": "agent",
    "security_audit_every": "off",
    "queue_push": "no",
    "bench_cmd": "bin/bench",
}

# Variables that never hold secrets. The env guards ignore reads of these, and a project can add its
# own with env_safe_names in the config.
SAFE_ENV = "HOME PATH TMPDIR TMP TEMP USER LOGNAME SHELL PWD OLDPWD LANG LC_ALL TERM TZ HOSTNAME EDITOR NODE_ENV CI"

# The credential files the secrets guard keeps agents away from when no list is set.
SECRET_PATHS_DEFAULT = [
    ".config/gcloud", ".config/gcloud/*", "application_default_credentials.json", ".aws/credentials",
    ".aws/config", ".azure", ".azure/*", ".ssh/id_*", ".netrc", ".npmrc", ".pypirc", ".docker/config.json",
    ".kube/config", ".git-credentials", ".infisical", ".infisical/*", ".railway", ".railway/*",
]

SPACE = " \t\n\r\f\v"   # [[:space:]] in POSIX


# ---------------------------------------------------------------- environment and output

def env(name, default=""):
    """$SHIPINETICS_<name>, else the default. A variable set to empty counts as set."""
    v = os.environ.get("SHIPINETICS_" + name)
    return default if v is None else v


def flag(name):
    return env(name, "0") == "1"


def home():
    """$HOME, as the bash tools use it (Python on Windows reads USERPROFILE instead)."""
    return native(os.environ.get("HOME") or os.path.expanduser("~"))


def out(text):
    """Write text and a newline to stdout as UTF-8, whatever the locale."""
    sys.stdout.buffer.write((text + "\n").encode("utf-8", "replace"))
    sys.stdout.flush()


def read_stdin():
    try:
        return sys.stdin.buffer.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return ""


def to_json(obj):
    """JSON as jq -n prints it: two-space indent, non-ASCII text as it is."""
    return json.dumps(obj, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- paths

def slashes(p):
    """The path with / separators (the lists and globs use /). It changes nothing outside Windows."""
    return p.replace("\\", "/") if WINDOWS else p


def native(p):
    """A path from bash (/c/x or /tmp/x on Windows) in the form that this Python uses. Unchanged
    elsewhere."""
    if WINDOWS and p:
        m = re.match(r"^/([A-Za-z])(/|$)", p)
        if m:
            p = m.group(1).upper() + ":/" + p[3:]
        elif p.startswith("/") and not p.startswith("//"):
            p = _from_msys(p)
        if re.match(r"^[a-z]:", p):
            p = p[0].upper() + p[1:]   # one form for the drive letter, as /c/ is for bash
        p = os.path.normpath(p)
    return p


_MSYS_PATHS = {}


def _from_msys(p):
    """A Git Bash path that isn't on a drive (/tmp/x, /usr/x) as a Windows path. Native Python
    reads /tmp/x as C:/tmp/x, but Git Bash's /tmp is the user's temp folder: TMP, which Git Bash
    passes on in Windows form, says where it is, with no process to start. For other paths cygpath
    answers, once for each path. Unchanged if neither can say."""
    top, _, rest = p[1:].partition("/")
    if top == "tmp":
        if "/tmp" not in _MSYS_PATHS:
            t = os.environ.get("TMP") or os.environ.get("TEMP") or ""
            # realpath gives the long name: TEMP can be a short one (C:/Users/RUNNER~1/...)
            _MSYS_PATHS["/tmp"] = os.path.realpath(t) if re.match(r"^[A-Za-z]:[\\/]", t) else ""
        base = _MSYS_PATHS["/tmp"]
        if base:
            return os.path.join(base, rest) if rest else base
    if p not in _MSYS_PATHS:
        import shutil
        import subprocess
        w, exe = p, shutil.which("cygpath")
        for opts in (["-l", "-w"], ["-w"]) if exe else ():   # an old cygpath has no -l (long names)
            try:
                r = subprocess.run([exe] + opts + [p], stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, timeout=10)
            except (OSError, subprocess.SubprocessError):
                break
            o = r.stdout.decode("utf-8", "replace").strip()
            if r.returncode == 0 and o:
                w = o
                break
        _MSYS_PATHS[p] = w
    return _MSYS_PATHS[p]


def posix(p):
    """A Windows path (C:\\x\\y or C:/x/y) in the form that Git Bash uses (/c/x/y), as
    sy_unix_path in lib.sh writes it, for files that the bash tools read too. Unchanged elsewhere."""
    if not WINDOWS:
        return p
    m = re.match(r"^([A-Za-z]):[\\/]*(.*)$", p, re.S)
    if m:
        rest = m.group(2).replace("\\", "/")
        return "/" + m.group(1).lower() + ("/" + rest if rest else "")
    return p.replace("\\", "/")


def logical_cwd():
    """The current folder as bash's $PWD names it (symlinks kept), else the real one."""
    pwd = native(os.environ.get("PWD") or "")   # Git Bash's PWD is /c/x or /tmp/x on Windows
    if pwd and os.path.isabs(pwd):
        try:
            if os.path.samefile(pwd, "."):
                return pwd
        except OSError:
            pass
    return os.getcwd()


def absolute(p):
    """`cd p && pwd`: an absolute path with . and .. removed, symlinks kept. None if p isn't a folder."""
    p = native(p)
    if not os.path.isabs(p):
        p = os.path.join(logical_cwd(), p)
    p = norm_path(p)
    return p if os.path.isdir(p) else None


def norm_path(p):
    """The same path without . and .. parts (no symlinks resolved)."""
    if WINDOWS:
        return os.path.normpath(p)
    parts = []
    for part in p.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def physical(p):
    """`cd p && pwd -P`, or None if p isn't a folder."""
    return os.path.realpath(p) if os.path.isdir(p) else None


def under(p, root):
    """The part of p after root and a separator, or None if p isn't inside root."""
    for sep in ("/", "\\") if WINDOWS else ("/",):
        pre = root.rstrip(sep) + sep
        if p.startswith(pre):
            return p[len(pre):]
    return None


def rel(root, p):
    """p relative to root, with / separators (unchanged if outside it). Compares resolved paths
    too, so a symlinked prefix (macOS /tmp is /private/tmp) still matches."""
    if p == root:
        return "."
    r = under(p, root)
    if r is not None:
        return slashes(r)
    rr = physical(root)
    if rr is None:
        return p
    if os.path.isdir(p):
        pp = os.path.realpath(p)
    else:
        d = os.path.dirname(p)
        while not os.path.isdir(d) and os.path.dirname(d) != d:
            d = os.path.dirname(d)
        pp = (os.path.realpath(d) if os.path.isdir(d) else d) + p[len(d):]
    if pp == rr:
        return "."
    r = under(pp, rr)
    return slashes(r) if r is not None else p


def first_line(path, prefix=""):
    """The first line of a file that starts with prefix, without the prefix and the line end.
    None if there is none or the file can't be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.rstrip("\n").rstrip("\r")
                if line.startswith(prefix):
                    return line[len(prefix):]
    except OSError:
        pass
    return None


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            return f.read()
    except OSError:
        return None


# ---------------------------------------------------------------- git

def git(args, cwd=None, env_extra=None, input_bytes=None):
    """Run git. Returns (exit code, stdout as text without the last newline)."""
    import subprocess
    e = None
    if env_extra:
        e = dict(os.environ)
        e.update(env_extra)
    try:
        p = subprocess.run(["git"] + list(args), cwd=cwd, env=e, input=input_bytes,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=None if input_bytes is not None else subprocess.DEVNULL)
    except OSError:
        return 127, ""
    return p.returncode, p.stdout.decode("utf-8", "replace").rstrip("\n")


def git_ok(args, cwd=None):
    return git(args, cwd)[0] == 0


def git_top(d=None):
    """The top folder of the git repo at d, or None."""
    rc, t = git(["-C", d or ".", "rev-parse", "--show-toplevel"])
    if rc != 0 or not t:
        return None
    return native(t)


def git_path(d, name):
    """`git rev-parse --git-path name` in d, as an absolute path, or None."""
    rc, p = git(["-C", d, "rev-parse", "--git-path", name])
    if rc != 0 or not p:
        return None
    p = native(p)
    return p if os.path.isabs(p) else os.path.join(d, p)


# ---------------------------------------------------------------- settings

def sy_dir(root):
    return os.path.join(root, DIR_NAME)


def cfg_file(path, key):
    """The key's value in a config file: the last line that sets it, without a trailing comment."""
    text = read_text(path)
    if text is None:
        return ""
    pat = re.compile(r"^[" + SPACE + "]*" + re.escape(key) + r"[" + SPACE + "]*=[" + SPACE + "]*")
    val = None
    for line in text.split("\n"):
        m = pat.match(line)
        if m:
            val = line[m.end():]
    if val is None:
        return ""
    val = re.sub(r"[" + SPACE + r"]#.*$", "", val)
    return val.rstrip(SPACE)


def cfg(root, key):
    """The configured value, or the default."""
    v = cfg_file(os.path.join(sy_dir(root), "config"), key)
    return v if v else DEFAULTS.get(key, "")


def is_set(root, key):
    """True if the project config sets the key itself."""
    text = read_text(os.path.join(sy_dir(root), "config"))
    if text is None:
        return False
    pat = re.compile(r"^[" + SPACE + "]*" + re.escape(key) + r"[" + SPACE + "]*=[" + SPACE + "]*[^" + SPACE + "#]")
    return any(pat.match(line) for line in text.split("\n"))


def user_dir():
    """The user's settings folder (config and secret-paths), for every project."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config")
    return os.path.join(base, "shipinetics")


def hook_off(name, root=None):
    """True if the hook is switched off: listed in $SHIPINETICS_HOOKS_OFF, or in hooks_off in the
    project's config, or (when the project doesn't set hooks_off) in the user's config."""
    if root and is_set(root, "hooks_off"):
        off = cfg(root, "hooks_off")
    else:
        off = cfg_file(os.path.join(user_dir(), "config"), "hooks_off")
    return (" %s " % name) in (" %s %s " % (env("HOOKS_OFF"), off))


def workspace(root):
    return bool(cfg(root, "packages"))


def safe_env_names(root=None):
    if root:
        return "%s %s" % (SAFE_ENV, cfg(root, "env_safe_names"))
    return SAFE_ENV


def secret_paths(root=None):
    """The secret-path globs in force: the project's list, else the user's, else the defaults. The
    first list found is the whole list."""
    files = ([os.path.join(sy_dir(root), "secret-paths")] if root else []) + [os.path.join(user_dir(), "secret-paths")]
    for f in files:
        if os.path.isfile(f):
            text = read_text(f) or ""
            globs = []
            for line in text.split("\n"):
                g = line.split("#", 1)[0].strip(SPACE)
                if g:
                    globs.append(g)
            return globs
    return list(SECRET_PATHS_DEFAULT)


# ---------------------------------------------------------------- bash patterns

_CLASSES = {
    "alpha": "a-zA-Z", "digit": "0-9", "alnum": "a-zA-Z0-9", "upper": "A-Z", "lower": "a-z",
    "space": r" \t\n\r\f\v", "blank": r" \t", "xdigit": "0-9A-Fa-f", "word": "a-zA-Z0-9_",
    "punct": r"!\"#$%&'()*+,\-./:;<=>?@\[\\\]\^_`{|}~", "cntrl": r"\x00-\x1f\x7f",
    "print": r"\x20-\x7e", "graph": r"\x21-\x7e",
}
_glob_cache = {}


def _bracket(pat, i):
    """Parse a bracket expression that starts at pat[i] == '['. Returns (regex, next index), or
    None if the bracket doesn't close (then '[' is a plain character)."""
    j = i + 1
    neg = False
    if j < len(pat) and pat[j] in "!^":
        neg = True
        j += 1
    items = []
    first = True
    while j < len(pat):
        c = pat[j]
        if c == "]" and not first:
            body = "".join(items)
            return ("[^" if neg else "[") + body + "]", j + 1
        first = False
        if c == "[" and pat[j + 1:j + 2] == ":":
            end = pat.find(":]", j + 2)
            if end > 0 and pat[j + 2:end] in _CLASSES:
                items.append(_CLASSES[pat[j + 2:end]])
                j = end + 2
                continue
        if c == "\\" and j + 1 < len(pat):
            items.append(re.escape(pat[j + 1]))
            j += 2
            continue
        if c == "-" and items and j + 1 < len(pat) and pat[j + 1] != "]":
            items.append("-")
            j += 1
            continue
        items.append(re.escape(c) if c in "\\^[]-" else c)
        j += 1
    return None


def glob_regex(pat):
    """A bash pattern ([[ s == pat ]]) as a compiled regex: * matches anything (/ and new lines
    too), ? one character, [...] a set, and \\ quotes the next character."""
    r = _glob_cache.get(pat)
    if r is not None:
        return r
    out_ = []
    i = 0
    while i < len(pat):
        c = pat[i]
        if c == "*":
            out_.append(".*")
            i += 1
        elif c == "?":
            out_.append(".")
            i += 1
        elif c == "\\":
            out_.append(re.escape(pat[i + 1]) if i + 1 < len(pat) else re.escape("\\"))
            i += 2
        elif c == "[":
            b = _bracket(pat, i)
            if b:
                out_.append(b[0])
                i = b[1]
            else:
                out_.append(re.escape(c))
                i += 1
        else:
            out_.append(re.escape(c))
            i += 1
    r = re.compile(r"\A" + "".join(out_) + r"\Z", re.S)
    _glob_cache[pat] = r
    return r


def glob_match(s, pat):
    return glob_regex(pat).match(s) is not None


def list_globs(path):
    """The globs of a list file: one per line, without comments and blanks."""
    text = read_text(path)
    if text is None:
        return None
    globs = []
    for line in text.split("\n"):
        g = line.split("#", 1)[0].strip(SPACE)
        if g:
            globs.append(g)
    return globs


def in_list(listfile, relpath):
    """The glob in the list that matches relpath, or None."""
    globs = list_globs(listfile)
    for g in globs or ():
        if glob_match(relpath, g):
            return g
    return None


def list_match(root, name, relpath):
    """The glob that matches relpath in one of the project's lists (protected-paths, test-paths,
    ui-paths), or None. A proposal in the pending folder is checked as the file it would replace,
    but protected-paths never covers it."""
    pre = DIR_NAME + "/pending/"
    if relpath.startswith(pre):
        if name == "protected-paths":
            return None
        relpath = relpath[len(pre):]
    return in_list(os.path.join(sy_dir(root), name), relpath)


def secret_match(path, globs):
    """The glob that covers the path, or None. A glob without / matches the file or folder name
    anywhere. A glob with / matches the end of the path. ~ is the home folder, and * also matches /."""
    h = slashes(home())
    p = slashes(path)
    if WINDOWS:   # a /c/x word in a Git Bash command names C:/x
        m = re.match(r"^/([A-Za-z])(/|$)", p)
        if m:
            p = m.group(1).upper() + ":/" + p[3:]
    if p.endswith("/"):
        p = p[:-1]
    if p == "~":
        p = h
    elif p.startswith("~/"):
        p = h + "/" + p[2:]
    base = p.rsplit("/", 1)[-1]
    for g in globs:
        if g.startswith("~/"):
            g = h + "/" + g[2:]
        if "/" in g:
            if glob_match(p, g) or glob_match(p, "*/" + g):
                return g
        elif glob_match(base, g):
            return g
    return None


# ---------------------------------------------------------------- the root, and git worktrees

def wt_main(d):
    """If d is the top of a linked git worktree, its main checkout, else None. It reads the .git
    file and the commondir file only, with no git call."""
    if not os.path.isfile(os.path.join(d, ".git")):
        return None
    g = first_line(os.path.join(d, ".git"), "gitdir: ")
    if not g:
        return None
    g = native(g)
    if not os.path.isabs(g):
        g = os.path.join(d, g)
    if not os.path.isfile(os.path.join(g, "commondir")):
        return None
    c = first_line(os.path.join(g, "commondir"))
    if c is None:
        return None
    c = native(c)
    if not os.path.isabs(c):
        c = os.path.join(g, c)
    c = absolute(c)
    if not c or os.path.basename(c) != ".git":
        return None
    return os.path.dirname(c)


def unexclude(path):
    """Remove the line "/.shipinetics/" that 0.11 and 0.12 wrote to a repo's info/exclude. Every
    other line stays. The file is written in place, so a symlink stays."""
    if not os.path.isfile(path):
        return
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return
    target = ("/" + DIR_NAME + "/").encode()
    lines = data.split(b"\n")
    if data.endswith(b"\n"):
        lines.pop()
    if not any(line.rstrip(b"\r") == target for line in lines):
        return
    kept = b"".join(line + b"\n" for line in lines if line.rstrip(b"\r") != target)
    try:
        with open(path, "r+b") as f:
            f.write(kept)
            f.truncate()
    except OSError:
        pass


def wt_unexclude(wt):
    ex = git_path(wt, "info/exclude")
    if ex:
        unexclude(ex)


def wt_tracked(wt):
    """True if the worktree's branch tracks (or has staged) a file in .shipinetics/."""
    rc, o = git(["-C", wt, "ls-files", "--", DIR_NAME])
    return bool(o.strip("\n"))


def wt_detach(wt):
    d = sy_dir(wt)
    try:
        os.remove(os.path.join(d, ".copied-from"))
    except OSError:
        pass
    gi = os.path.join(d, ".gitignore")
    if os.path.isfile(gi) and (read_text(gi) or "").rstrip("\n") == "*" and \
            not git_ok(["-C", wt, "ls-files", "--error-unmatch", "--", DIR_NAME + "/.gitignore"]):
        try:
            os.remove(gi)
        except OSError:
            pass


def wt_tracked_now(wt):
    """wt_tracked, but runs git only when the worktree's index changed since the last check."""
    mark = os.path.join(sy_dir(wt), ".cache", "wt-checked")
    gd = first_line(os.path.join(wt, ".git"), "gitdir: ")
    if gd:
        gd = native(gd)
        if not os.path.isabs(gd):
            gd = os.path.join(wt, gd)
        idx = os.path.join(gd, "index")
        try:
            if os.path.isfile(mark) and os.path.isfile(idx) and \
                    not os.stat(idx).st_mtime_ns > os.stat(mark).st_mtime_ns:
                return False
        except OSError:
            pass
    if wt_tracked(wt):
        return True
    try:
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "a"):
            os.utime(mark, None)
    except OSError:
        pass
    return False


_SKIP = (".cache", "pending", "explainers")


def _files(top, skip_names=()):
    """The regular files under top (not symlinks), relative, with / separators. Folders named
    .cache, pending and explainers directly in top are left out, and so are the top-level names in
    skip_names."""
    found = []
    for dirpath, dirnames, filenames in os.walk(top):
        r = os.path.relpath(dirpath, top)
        if r == ".":
            dirnames[:] = [n for n in dirnames if n not in _SKIP]
        for n in filenames:
            full = os.path.join(dirpath, n)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            rp = n if r == "." else slashes(os.path.join(r, n))
            if rp in skip_names:
                continue
            found.append(rp)
    return found


def wt_stale(wt):
    """True if the worktree's copy of .shipinetics/ is older than its source."""
    d = sy_dir(wt)
    m = first_line(os.path.join(d, ".copied-from"))
    if not m:
        return False
    src = sy_dir(native(m))
    if not os.path.isdir(src):
        return False
    try:
        t = os.stat(os.path.join(d, ".copied-from")).st_mtime_ns
    except OSError:
        return False
    for f in _files(src):
        try:
            if os.stat(os.path.join(src, f)).st_mtime_ns > t:
                return True
        except OSError:
            pass
    return False


def wt_sync(wt, main):
    """Copy the main checkout's .shipinetics/ into the worktree, without .cache/, pending/ and
    explainers/. Fails (False) when the main checkout has none, or when the worktree's branch tracks
    files in .shipinetics/ (then nothing is copied or deleted)."""
    import shutil
    src, dst = sy_dir(main), sy_dir(wt)
    if not os.path.isdir(src):
        return False
    wt_unexclude(wt)
    if wt_tracked(wt):
        wt_detach(wt)
        return False
    try:
        os.makedirs(dst, exist_ok=True)
    except OSError:
        return False
    first = not os.path.isfile(os.path.join(dst, ".copied-from"))
    if not first:
        for f in _files(dst, (".copied-from", ".gitignore")):
            if not os.path.exists(os.path.join(src, f)):
                try:
                    os.remove(os.path.join(dst, f))
                except OSError:
                    pass
    for f in _files(src, (".gitignore",)):
        target = os.path.join(dst, f)
        if first and (os.path.exists(target) or os.path.islink(target)):
            continue
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(os.path.join(src, f), target)
        except OSError:
            pass
    try:
        with open(os.path.join(dst, ".gitignore"), "w") as f:
            f.write("*\n")
        with open(os.path.join(dst, ".copied-from"), "w") as f:
            f.write(posix(main) + "\n")   # the bash tools read it too
    except OSError:
        pass
    return True


def find_root(start=None):
    """The nearest folder at or above start (default: the project dir, else the current folder)
    that holds .shipinetics/, or None. A linked git worktree of a set-up repo is a root too: the first
    call there copies the main checkout's settings into it."""
    d = absolute(start or os.environ.get("CLAUDE_PROJECT_DIR") or logical_cwd())
    if not d:
        return None
    while True:
        sd = sy_dir(d)
        if os.path.isfile(os.path.join(d, ".git")):
            if os.path.isfile(os.path.join(sd, ".copied-from")):
                if wt_tracked_now(d):
                    wt_detach(d)
                elif not os.path.isfile(os.path.join(sd, ".gitignore")) or wt_stale(d):
                    wt_sync(d, native(first_line(os.path.join(sd, ".copied-from")) or ""))
                return d
            if not os.path.isfile(os.path.join(sd, "config")):
                m = wt_main(d)
                if m and os.path.isdir(sy_dir(m)) and wt_sync(d, m):
                    return d
        if os.path.isdir(sd):
            if os.path.isdir(os.path.join(d, ".git")):
                unexclude(os.path.join(d, ".git", "info", "exclude"))
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def package_of(root, relpath):
    """The package folder that a path relative to root belongs to, or None. A linked git worktree of
    a package, in its own folder directly in the root, counts as a package too."""
    pkgs = cfg(root, "packages").split()
    for p in pkgs:
        if relpath == p or relpath.startswith(p + "/"):
            return p
    first = relpath.split("/", 1)[0]
    if first in ("", ".", "..") or relpath.startswith("/"):
        return None
    m = wt_main(os.path.join(root, first))
    if not m:
        return None
    m = os.path.realpath(m)
    for p in pkgs:
        pd = os.path.join(root, p)
        if os.path.isdir(pd) and os.path.realpath(pd) == m:
            return first
    return None


# ---------------------------------------------------------------- hook input and replies

class Hook:
    """The input of a hook call, read once. Claude Code sends snake_case fields (tool_name,
    tool_input.*). Antigravity sends camelCase protojson (toolCall.name, toolCall.args.*,
    workspacePaths)."""

    def __init__(self, text):
        self.text = text
        try:
            self.data = json.loads(text) if text.strip() else None
        except ValueError:
            self.data = None
        d = self.data
        h = ""
        if isinstance(d, dict) and any(k in d for k in ("toolCall", "hookEventName", "workspacePaths", "conversationId")):
            h = "antigravity"
        if not h and os.environ.get("PLUGIN_ROOT") and not os.environ.get("CLAUDE_PLUGIN_ROOT"):
            h = "antigravity"
        self.harness = h or "claude"

    def field(self, path):
        """A value as `jq -r '.path // empty'` prints it, without the last new line."""
        v = self.data
        for p in path.split("."):
            v = v.get(p) if isinstance(v, dict) else None
        if v is None or v is False:
            return ""
        if isinstance(v, str):
            s = v
        elif v is True:
            s = "true"
        elif isinstance(v, (int, float)):
            s = json.dumps(v)
        else:
            s = json.dumps(v, indent=2, ensure_ascii=False)
        return s.replace("\0", "").rstrip("\n")   # bash drops NUL bytes from $(...) too

    def cwd(self):
        d = ""
        if isinstance(self.data, dict):
            d = self.field("cwd")
            if not d:
                ws = self.data.get("workspacePaths")
                if isinstance(ws, list) and ws and isinstance(ws[0], str):
                    d = ws[0]
        if not d:
            d = os.environ.get("CLAUDE_PROJECT_DIR") or logical_cwd()
        return native(d)

    def tool(self):
        return self.field("tool_name") or self.field("toolCall.name")

    def command(self):
        return self.field("tool_input.command") or self.field("toolCall.args.CommandLine")

    def file_path(self):
        for k in ("tool_input.file_path", "tool_input.notebook_path", "toolCall.args.Path",
                  "toolCall.args.TargetFile", "toolCall.args.AbsolutePath", "toolCall.args.NotebookPath"):
            v = self.field(k)
            if v:
                return native(v)
        return ""

    def agent_type(self):
        return self.field("agent_type") or self.field("agentType")

    def has_agent_type(self):
        d = self.data
        return isinstance(d, dict) and (d.get("agent_type") is not None or d.get("agentType") is not None)

    def event(self):
        return self.field("hook_event_name") or self.field("hookEventName")


def pretool_reply(harness, decision, reason):
    """PreToolUse deny or ask output."""
    if harness == "antigravity":
        out(to_json({"decision": decision, "reason": reason}))
    else:
        out(to_json({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                            "permissionDecisionReason": reason}}))


def posttool_context(harness, text):
    """PostToolUse output that tells the agent something without blocking it (Claude Code only)."""
    if harness == "claude":
        out(to_json({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))


def session_start_reply(harness, msg, ctx):
    if harness == "antigravity":
        out(to_json({"injectSteps": [{"systemMessage": {"systemMessage": ctx, "metadata": {"user_markdown": msg}}}]}))
    else:
        out(to_json({"systemMessage": msg, "hookSpecificOutput": {"hookEventName": "SessionStart",
                                                                   "additionalContext": ctx}}))


# ---------------------------------------------------------------- verify tiers

def key_suffix(pkg):
    return "-" + pkg.replace("/", "_") if pkg else ""


def verify_excludes(root, pkg):
    ex = [":(exclude)%s/.cache" % DIR_NAME, ":(exclude)%s" % cfg(root, "evidence_dir")]
    if pkg:
        ws = cfg(root, "package_worksheets_dir")
        if ws:
            ex.append(":(exclude)%s" % ws)
    else:
        ex += [":(exclude)%s" % cfg(root, "worksheets_dir"), ":(exclude)%s" % cfg(root, "feedback_file")]
    return ex


def fingerprint(repo, excludes):
    """The hash of the working tree's contents (tracked and untracked, minus ignored files and the
    excluded paths), as sy_fingerprint in lib.sh computes it, so the two compare. None if the folder
    isn't a usable git repo."""
    import shutil
    import tempfile
    if not git_ok(["-C", repo, "rev-parse", "--git-dir"]):
        return None
    paths, add_excl = [], []
    for p in excludes:
        bare = p[len(":(exclude)"):] if p.startswith(":(exclude)") else p
        paths.append(bare)
        if not git_ok(["-C", repo, "check-ignore", "-q", bare]):
            add_excl.append(p)
    tree = ""
    fd, idx = tempfile.mkstemp(prefix="sy-index.", dir=os.environ.get("TMPDIR") or None)
    os.close(fd)
    try:
        real = git_path(repo, "index")
        ok = real is not None
        if ok:
            if os.path.isfile(real):
                shutil.copy2(real, idx)
            else:
                os.remove(idx)
            e = {"GIT_INDEX_FILE": idx}
            if not os.path.isfile(real):
                ok = git(["read-tree", "--empty"], repo, e)[0] == 0
            if ok:
                ok = git(["add", "-A", "--", "."] + add_excl, repo, e)[0] == 0
            if ok and paths:
                ok = git(["rm", "-r", "-q", "--cached", "--ignore-unmatch", "--"] + paths, repo, e)[0] == 0
            if ok:
                rc, tree = git(["write-tree"], repo, e)
                if rc != 0:
                    tree = ""
    except OSError:
        tree = ""
    finally:
        try:
            os.remove(idx)
        except OSError:
            pass
    if tree:
        return tree
    return _fingerprint_fallback(repo, excludes)


def _fingerprint_fallback(repo, excludes):
    """HEAD, the diff and the untracked files, hashed as the bash fallback hashes them."""
    import hashlib
    import subprocess

    def run(args):
        try:
            p = subprocess.run(["git"] + args, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL)
            return p.returncode, p.stdout
        except OSError:
            return 127, b""
    buf = bytearray()
    rc, o = run(["rev-parse", "HEAD"])
    if rc == 0:
        buf += o
    rc, o = run(["diff", "HEAD", "--binary", "--", "."] + list(excludes))
    if rc == 0:
        buf += o
    else:
        buf += run(["diff", "--cached", "--binary"])[1] + run(["diff", "--binary"])[1]
    rc, o = run(["ls-files", "--others", "--exclude-standard", "-z", "--", "."] + list(excludes))
    for name in o.split(b"\0"):
        if not name:
            continue
        buf += name + b"\n"
        full = os.path.join(repo, name.decode("utf-8", "surrogateescape"))
        if os.path.isfile(full):
            h = hashlib.sha1()
            with open(full, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 16), b""):
                    h.update(chunk)
            buf += h.hexdigest().encode() + b"  " + name + b"\n"
    return hashlib.sha1(bytes(buf)).hexdigest()


def changed_paths(repo, since=""):
    """Changed paths relative to the repo: uncommitted changes, untracked files, and files changed
    by commits since the given commit. Sorted, without duplicates."""
    names = set()
    rc, o = git(["-C", repo, "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", "HEAD", "--"])
    if rc != 0:
        rc, o = git(["-C", repo, "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", "--cached", "--"])
    names.update(o.split("\n"))
    names.update(git(["-C", repo, "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard"])[1].split("\n"))
    if since:
        names.update(git(["-C", repo, "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", since,
                          "HEAD", "--"])[1].split("\n"))
    names.discard("")
    return sorted(names)


def has_quick(root, pkg):
    return bool(cfg(root, "package_verify_quick_cmd" if pkg else "verify_quick_cmd"))


def verify_cmd(root, tier, pkg):
    """The tier's command, "" if none. quick falls back to the complete command."""
    c = ""
    if pkg:
        if tier == "quick":
            c = cfg(root, "package_verify_quick_cmd")
        c = c or cfg(root, "package_verify_cmd")
        return c.replace("{package}", pkg)
    if tier == "quick":
        c = cfg(root, "verify_quick_cmd")
    return c or cfg(root, "verify_cmd")


def verify_configured(root, pkg):
    """True if there's a verify command to run."""
    import shutil
    c = verify_cmd(root, "complete", pkg)
    if not c:
        return False
    if pkg:
        return True
    b = c.split(" ", 1)[0]
    p = os.path.join(root, b)
    return (os.path.isfile(p) and os.access(p, os.X_OK)) or shutil.which(b) is not None


def verify_passed(root, pkg, tier):
    """True if that tier (or complete) has passed on exactly the current code."""
    cache = os.path.join(sy_dir(root), ".cache")
    sfx = key_suffix(pkg)
    fp = fingerprint(os.path.join(root, pkg) if pkg else root, verify_excludes(root, pkg))
    if not fp:
        return False
    if fp == (read_text(os.path.join(cache, "pass-complete" + sfx)) or "").rstrip("\n"):
        return True
    return tier == "quick" and fp == (read_text(os.path.join(cache, "pass-quick" + sfx)) or "").rstrip("\n")
