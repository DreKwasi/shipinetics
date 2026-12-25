"""hooks: the tool hooks of Shipinetics (the guards and the verify after a commit).

Each hook has a thin bash launcher in scripts/ (guard-secrets.sh and the rest), which the harness
configs name. The launcher runs `python3 -I -S run.py <name>` with the hook input on stdin. A hook
prints nothing to let the action through, a PreToolUse reply to deny it or ask the user, or a
PostToolUse context to tell the agent something. An error in a hook lets the action through: the
hook prints one line on stderr, and exits 1 in Claude Code (a non-blocking error) and 0 elsewhere.

The rules are the ones that the bash hooks had, rule for rule, and the bash tests check them. Bash
regexes become Python ones: ^ and $ become \\A and \\Z, [[:space:]] becomes the six ASCII space
characters, and [[:alnum:]_] becomes \\w. A cheap text check runs before each costly step, and it
only skips a step that can't match: the gates look for their command's name in the raw command
before they run the sanitizer, which in gate mode only blanks whole words and adds no letters.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sylib as sy  # noqa: E402

SP = r"[ \t\n\r\f\v]"    # [[:space:]]
SPC = r" \t\n\r\f\v"     # [:space:] in a bracket
BL = r"[ \t]"            # [[:blank:]]
PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def runnable(cmd, mode, names=""):
    """The text of cmd that can run (sanitize.py). If the sanitizer fails, all of cmd, so that the
    guard judges more, never less."""
    try:
        import sanitize
        return sanitize.sanitize(mode, names, cmd).rstrip("\n")
    except Exception:
        return cmd


def cd_target(text):
    """The folder of a leading "cd <dir> &&" in text, if it is a plain path to a folder."""
    m = re.match(SP + "*cd" + SP + "+([^" + SPC + ";&|]+)" + SP + "*&&", text)
    return m.group(1) if m else ""


def resolve_dir(d, cwd, unquote=False):
    """d as a folder: ~ is the home folder and a relative path is under cwd. cwd if d isn't a folder."""
    if not d:
        return cwd
    if d.startswith("~"):
        d = sy.home() + d[1:]
    if unquote:
        for q in ('"', "'"):
            if d.endswith(q):
                d = d[:-1]
            if d.startswith(q):
                d = d[1:]
    d = sy.native(d)
    if not os.path.isabs(d):
        d = os.path.join(cwd, d)
    return d if os.path.isdir(d) else cwd


# ---------------------------------------------------------------- guard-secrets

ENV_TOKENS = ("process.env", "import.meta.env", "Deno.env", "Bun.env", "os.environ", "os.getenv", "ENV[",
              "ENV.", "getenv(", "System.getenv", "$env:", "GetEnvironmentVariable")
SECRET_WORDS = ("KEY", "SECRET", "TOKEN", "PASSWORD", "PASSWD", "CREDENTIAL", "PRIVATE", "DSN")


def guard_secrets(h):
    """PreToolUse hook for Bash and Read. Keeps secret values out of the agent's context.

    Secrets live in a vault (e.g. Google Secret Manager) and reach processes as environment
    variables. The agent never needs to see their values, so this blocks:
      - dumping the environment (env, printenv, export -p, declare -x, /proc/*/environ, ps e)
      - inline interpreter one-liners that read the environment (node -e "process.env...", python -c "os.environ...")
      - echoing or printing variables whose names look like secrets
      - reading a vault directly (gcloud secrets versions access, vault kv get, aws secretsmanager, op read, ...)
      - reading or naming a secret file: by default gcloud ADC, ~/.aws/credentials, SSH keys, .netrc
        and the like. You choose the files with a secret-paths list (one glob per line) in the
        project's .shipinetics/ or in ~/.config/shipinetics/ for every project (sylib.secret_paths).

    Active in every project, because secrets in your shell environment are exposed everywhere.
    Switch it off with "hooks_off = secrets" in the project or user config. Run things that need
    secrets through bin/with-secrets (or the project's secrets_runner), which injects them without
    printing them.

    Not judged: reads of variables that never hold secrets (HOME, PATH, TMPDIR, NODE_ENV, CI and the
    rest of SAFE_ENV in sylib, plus the project's env_safe_names), heredoc bodies written to a file,
    and the pattern given to grep, rg and similar search commands. Start Claude Code with
    SHIPINETICS_ALLOW_ENV_READ=1 to turn this off for a session.

    It's a backstop that matches command text, not a sandbox. The stronger layer is
    CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1, which strips credentials from every command Claude runs.
    """
    if sy.flag("ALLOW_ENV_READ"):
        return None
    root = sy.find_root(h.cwd())
    if sy.hook_off("secrets", root):
        return None
    runner = sy.cfg(root, "secrets_runner") if root else "bin/with-secrets"

    def deny(what):
        return ("deny", "shipinetics: blocked because this would %s. Secrets here live in a vault and reach the "
                "app as environment variables, so agents never read their values. To run something that needs "
                "secrets, use %s <command>. To check a variable is set without seeing it: [ -n \"${NAME+x}\" ] && "
                "echo set. If the user really wants this, they can run it themselves or start the session with "
                "SHIPINETICS_ALLOW_ENV_READ=1." % (what, runner))

    globs = sy.secret_paths(root)

    def secret_file(path, verb):
        g = sy.secret_match(path, globs) if globs else None
        if g is not None:
            return deny("%s a secret file (%s matches '%s' in the secret-paths list)" % (verb, path, g))
        return None

    if h.tool() in ("Read", "read_file", "view_file"):
        return secret_file(h.file_path(), "read")

    cmd = h.command()
    if not cmd:
        return None
    # Judge only what would run. If the sanitizer fails, judge the whole command.
    cmd = runnable(cmd, "cmd", sy.safe_env_names(root))

    # Command position: start of the command, or after ; & | ( $( ` a newline or " -- " (as in
    # evidence run -- cmd), optionally behind a wrapper (the secrets runner included).
    wrap = "with-secrets"
    rb = runner.split(" ", 1)[0].rsplit("/", 1)[-1]
    if rb and rb != "with-secrets":
        wrap += "|" + re.escape(rb)
    pos = (r"(\A|[;&|(`\n]|\$\(|" + SP + "--" + SP + ")" + SP + "*((sudo|exec|command|nohup|time|[^" + SPC +
           ";&|]*(" + wrap + "))" + SP + "+)*")
    upper = cmd.upper()
    checks = (
        ("env" in cmd, pos + "env(" + SP + "+-[A-Za-z0-9]+)*" + BL + r"*(\Z|[|;&>)`\n])", 0,
         "print the whole environment"),
        ("printenv" in cmd, pos + "printenv(" + SP + r"|\Z)", 0, "print environment variables"),
        (any(w in cmd for w in ("export", "declare", "typeset", "set", "compgen")),
         pos + "(export" + SP + "+-p|export" + BL + r"*(\Z|[;&|>\n])|declare" + SP + "+-[A-Za-z]*[xp]|typeset" +
         SP + "+-[A-Za-z]*x|set" + BL + r"*(\Z|[;&|>\n])|compgen" + SP + "+-[A-Za-z]*e)", 0,
         "print exported variables"),
        ("/proc/" in cmd, "/proc/[^" + SPC + "]*/environ", 0, "read a process environment from /proc"),
        ("ps" in cmd, pos + "ps" + SP + "+([^;&|]*" + SP + ")?(e|eww?|auxe|axe|-[A-Za-z]*E)(" + SP + r"|\Z)", 0,
         "print process environments with ps"),
        (any(t in cmd for t in ENV_TOKENS),
         r"(\A|[^A-Za-z0-9_])(node|nodejs|deno|bun|tsx|ts-node|python|python3|ruby|perl|php|irb)([^A-Za-z0-9_].*)?"
         r"(process\.env|import\.meta\.env|Deno\.env|Bun\.env|os\.environ|os\.getenv|ENV\[|ENV\.(fetch|to_h|each|keys)"
         r"|getenv\(|System\.getenv|\$env:|GetEnvironmentVariable)", 0,
         "read environment variables from an inline script"),
        ("$" in cmd and any(w in upper for w in SECRET_WORDS),
         r"(\A|[^A-Za-z0-9_])(echo|printf|print)(" + SP + r"[^;&|]*)?\$\{?[A-Za-z0-9_]*"
         r"(KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|DSN)", re.I | re.A,
         "print a secret-looking variable"),
        (True,
         "gcloud" + SP + "+((alpha|beta)" + SP + "+)?secrets" + SP + "+versions" + SP + "+access|gcloud" + SP +
         "+auth" + SP + "+(application-default" + SP + "+)?print-(access|identity)-token|vault" + SP + "+(kv" + SP +
         "+get|read)(" + SP + r"|\Z)|aws" + SP + "+secretsmanager" + SP + "+get-secret-value|aws" + SP + "+ssm" + SP +
         "+get-parameters?" + SP + ".*--with-decryption|az" + SP + "+keyvault" + SP + "+secret" + SP +
         r"+(show|download)|(\A|[^A-Za-z0-9_-])op" + SP + "+(read|item" + SP + "+get)(" + SP + r"|\Z)|doppler" + SP +
         "+secrets|infisical" + SP + "+(secrets|export)|security" + SP + "+find-(generic|internet)-password", 0,
         "read a secret straight from the vault"),
    )
    for maybe, rx, flags, what in checks:
        if maybe and re.search(rx, cmd, re.S | flags):
            return deny(what)
    # Any word in the command that names a secret file (quotes, redirections and separators split words).
    for w in dict.fromkeys(re.split("[ \t;&|()<>=\"'`\n]+", cmd)):
        if w:
            r = secret_file(w, "touch")
            if r:
                return r
    return None


# ---------------------------------------------------------------- guard-edits

def guard_edits(h):
    """PreToolUse hook for Edit, Write and NotebookEdit. Two rules, each active only when its list
    exists in .shipinetics/ (so the hook does nothing in projects that aren't set up):

      protected-paths   Existing files matching these globs can't be modified. New files are fine,
                        so test-writer can add acceptance tests, which then stay fixed. To change one,
                        an agent writes the full new version to .shipinetics/pending/<path>, and a
                        human reviews and applies it with shipinetics-config apply.
      test-paths        Only the shipinetics:test-writer subagent may create or edit test files, and
                        test-writer may edit nothing except test files and the testing docs.

    Globs are bash patterns relative to the Shipinetics root, and * also matches /. Switch this hook
    off with "hooks_off = edits" in the project or user config. Per-session overrides, set when
    starting Claude Code:
      SHIPINETICS_UNLOCK=1               edit protected paths
      SHIPINETICS_ALLOW_AUTHOR_TESTS=1   let any agent edit tests

    These cover Claude's file tools only. Bash can still write files, which is why reviewers check
    test diffs too.
    """
    cwd = h.cwd()
    path = h.file_path()
    if not path:
        return None
    if not os.path.isabs(path):
        path = os.path.join(sy.find_root(cwd) or cwd, path)
    path = sy.norm_path(path)   # so .. can't step out of the pending folder past the rules

    # The rules are those of the project that holds the file, not of the session's folder: a session
    # can edit another repo, and that repo's lists apply there (none, if it isn't set up).
    start = os.path.dirname(path)
    while not os.path.isdir(start) and os.path.dirname(start) != start:
        start = os.path.dirname(start)
    root = sy.find_root(start)
    if not root or sy.hook_off("edits", root):
        return None
    dn = sy.DIR_NAME
    rel = sy.rel(root, path)
    is_test_writer = h.agent_type().endswith("test-writer")
    # A proposal in the pending folder is never protected itself, and the other rules check it as the
    # file it would replace (sylib.list_match does both).
    pending = dn + "/pending/"
    target_rel = rel[len(pending):] if rel.startswith(pending) else rel

    # ---- 1. protected paths: existing files only ----
    if not sy.flag("UNLOCK") and os.path.exists(path):
        g = sy.list_match(root, "protected-paths", rel)
        if g is not None:
            return ("deny", "%s is protected (matches '%s' in %s/protected-paths). These files define what done "
                    "means, so they don't change to fit the implementation. If you think the file is wrong, write "
                    "the full new version to %s/pending/%s, add your reasoning under 'Test change requests' in your "
                    "worksheet, and carry on with the rest of the task. A human reviews it and applies it. At the "
                    "end of the task, run shipinetics-config pending and give the user its output: it says why they "
                    "must apply the change, and it gives the exact command." % (rel, g, dn, dn, rel))

    # ---- 2. test ownership ----
    # Antigravity's PreToolUse payload omits agentType for both main agents and subagents, so enforce
    # test ownership there only when an agent type is present (otherwise test-writer is blocked too).
    if h.harness == "antigravity" and not h.has_agent_type():
        return None
    if sy.flag("ALLOW_AUTHOR_TESTS") or not os.path.isfile(os.path.join(sy.sy_dir(root), "test-paths")):
        return None
    g = sy.list_match(root, "test-paths", rel)
    if g is not None:
        if not is_test_writer:
            return ("deny", "%s is a test file (matches '%s' in %s/test-paths). The agent that writes the code "
                    "doesn't write its tests. Spawn the shipinetics:test-writer subagent with the spec or acceptance "
                    "criteria and the files under test, and let it write or change tests in its own context. If an "
                    "existing test looks wrong, give test-writer your reasoning and the spec, and it decides."
                    % (rel, g, dn))
    elif is_test_writer:
        guide, index = sy.cfg(root, "testing_guide_file"), sy.cfg(root, "test_index_file")
        if not (target_rel.startswith("docs/testing/") or target_rel in (guide, index)):
            return ("deny", "test-writer only edits test files (%s/test-paths) and the testing docs (%s, %s). %s is "
                    "source. Report the change you need (a bug, an export, a test seam) in your final report "
                    "instead." % (dn, guide, index, rel))
    return None


# ---------------------------------------------------------------- guard-pr

def guard_pr(h):
    """PreToolUse hook for Bash. Blocks `gh pr create` and `gh pr ready` until the complete verify
    has passed on exactly this code (shipinetics-verify). It doesn't ask for evidence: evidence is
    recorded only when the user asks for it (shipinetics:evidence).

    Works from the repo the command runs in, so in workspace mode it checks the package repo. Active
    only when a .shipinetics/ folder exists at or above that repo. A branch that changes only docs and
    Markdown passes with no verify. Start Claude Code with SHIPINETICS_SKIP_VERIFY=1 (or its old name,
    SHIPINETICS_ALLOW_NO_EVIDENCE=1) to skip the gate for a session. Switch it off for a project with
    "hooks_off = pr" in its config.
    """
    if sy.flag("ALLOW_NO_EVIDENCE") or sy.flag("SKIP_VERIFY"):
        return None
    cmd = h.command()
    if "gh" not in cmd:
        return None
    # Judge only text that can run: an inert heredoc body, a commit message, a search pattern or a
    # comment line can name the command without running it.
    run = runnable(cmd, "gate")
    if not re.search(r"(\A|[^\w.-])gh" + SP + "+pr" + SP + r"+(create|ready)([^\w-]|\Z)", run):
        return None
    # A leading "cd <dir> &&" decides where gh runs. Follow it when it's a plain path.
    cwd = h.cwd()
    cwd = resolve_dir(cd_target(cmd), cwd)
    repo = sy.git_top(cwd)
    root = sy.find_root(repo) if repo else None
    if not root or sy.hook_off("pr", root):
        return None

    # Docs only: nothing to verify.
    base = ""
    for b in ("origin/main", "main", "origin/master", "master"):
        if sy.git_ok(["-C", repo, "rev-parse", "-q", "--verify", b]):
            base = sy.git(["-C", repo, "merge-base", "HEAD", b])[1]
            break
    changed = sy.changed_paths(repo, base)
    if changed and all(c.startswith("docs/") or c.endswith(".md") for c in changed):
        return None

    # The complete verify must have passed on exactly this code. The agent may only have run the
    # quick tier, so this is where the complete tier is guaranteed. A recorded pass is reused, so this
    # costs nothing when the agent already ran it. A repo under the root that isn't one of the
    # workspace's packages has no verify command of its own, so there's nothing to require.
    pkg = sy.rel(root, repo) if root != repo else ""
    if pkg and not (sy.workspace(root) and sy.package_of(root, pkg) is not None):
        return None
    if sy.verify_configured(root, pkg) and not sy.verify_passed(root, pkg, "complete"):
        return ("deny", "shipinetics: the complete verify hasn't passed on this exact code, so the PR can't open "
                "yet. Run shipinetics-verify (it runs %s and records the pass), fix anything that fails, then open "
                "the PR again." % sy.verify_cmd(root, "complete", pkg))
    return None


# ---------------------------------------------------------------- guard-installs

def guard_installs(h):
    """PreToolUse hook for Bash. Asks the user to confirm before an agent installs or updates a skill,
    plugin, marketplace or MCP server, and reminds them to scan it with SkillSpector first. Anything
    new, and any new version, gets the same permissions as your agents, so a human checks it.

    Active in every project. Start Claude Code with SHIPINETICS_ALLOW_INSTALLS=1 to skip it for a
    session, or switch it off with "hooks_off = installs" in the project or user config.
    """
    if sy.flag("ALLOW_INSTALLS"):
        return None
    cmd = h.command()
    if not any(w in cmd for w in ("skills", "plugin", "mcp", "shipinetics")):
        return None
    if sy.hook_off("installs", sy.find_root(h.cwd())):
        return None
    # Installs and updates: an update pulls new code too. `skills check` counts: it can update and
    # remove skills while it checks. bin/skills-outdated is the read-only check. shipinetics-update
    # merge brings a new Shipinetics release, hooks included, into a clone that Claude Code or
    # Antigravity may read from. Judge only text that can run: an inert heredoc body, a commit
    # message, a search pattern or a comment line can name an install without running it.
    run = runnable(cmd, "gate")
    rx = ("(npx|bunx|pnpm" + SP + "+dlx)" + SP + "+(-y" + SP + "+)?skills" + SP + "+(add|update|check)|claude" + SP +
          "+plugin" + SP + "+(install|update|marketplace" + SP + "+(add|update))|claude" + SP + "+mcp" + SP +
          "+add|agy" + SP + "+plugin" + SP + "+(install|update|import)|shipinetics-update(" + SP + "+-C" + SP +
          "+[^" + SPC + "]+)?" + SP + r"+merge|(\A|[" + SPC + ";&|/\"'])shipinetics(-antigravity)?[\"']?" + SP +
          "+install(" + SP + r"|\Z)")
    if not re.search(rx, run, re.S):
        return None
    # A plain `shipinetics install ... --dry-run` changes nothing, so it needs no yes. Only a single
    # command of plain words counts: no ; & | < > ( ) $ ` or quotes, so no second command can ride along.
    word = "[A-Za-z0-9_.=/~-]+"
    dry = (r"\A" + SP + "*([A-Za-z0-9_./~-]*/)?shipinetics(-antigravity)?(" + SP + "+" + word + ")*" + SP +
           "+--dry-run(" + SP + "+" + word + ")*" + SP + r"*\Z")
    if re.search(dry, cmd, re.S):
        return None
    import shutil
    if shutil.which("skillspector"):
        advice = ("Scan the source first with: skillspector scan <source> --no-llm. Approve only if the result is "
                  "SAFE, or CAUTION after reading the findings.")
    else:
        advice = ("SkillSpector isn't installed, so this hasn't been scanned. Install it (uv tool install "
                  "git+https://github.com/NVIDIA/skillspector.git) and scan the source first, or approve only if you "
                  "trust it.")
    return ("ask", "shipinetics: this installs or updates agent tooling that will run with your permissions. %s For "
            "a Shipinetics companion, shipinetics-companions shows the result recorded for the scanned version. "
            "Three companions (security-audit, Impeccable, tasteskill) score DO_NOT_INSTALL in static mode, and "
            "their findings were checked by hand as false positives. See shipinetics:security-scans." % advice)


# ---------------------------------------------------------------- verify-after-commit

def _tail(text, lines, nbytes, newline):
    """`printf '%s[\\n]' text | tail -n lines | tail -c nbytes`, as $(...) gives it."""
    t = "\n".join(text.split("\n")[-lines:]) + ("\n" if newline else "")
    return t.encode("utf-8", "replace")[-nbytes:].decode("utf-8", "replace").rstrip("\n")


def verify_after_commit(h):
    """PostToolUse hook for Bash. After a command that runs `git commit`, it runs the quick verify
    (shipinetics-verify quick) on the repo the commit went to, and tells the agent the result. It never
    blocks: the commit has happened, and a failing test can be expected mid-task (the tests of changed
    behaviour fail until test-writer updates them). The complete verify stays the gate, before push and
    before PR.

    Runs only in a set-up project with a quick tier (verify_quick_cmd, or package_verify_quick_cmd in
    workspace mode): without one, quick would run the complete tier, which takes minutes. Says nothing
    when a pass is already recorded for this exact code, so it reports once per change. Switch it off
    with "hooks_off = verify", or SHIPINETICS_HOOKS_OFF=verify for a session.
    """
    if h.harness != "claude":
        return None
    cmd = h.command()
    if "commit" not in cmd:
        return None
    # Judge only text that can run, so a commit message or a search that names `git commit` doesn't
    # count. If the sanitizer fails, judge all of it: a run too many costs seconds, not a wrong result.
    run = runnable(cmd, "gate")
    if not re.search(
            r"(\A|[^\w.-])git(" + SP + "+(-C|-c)" + SP + "+[^" + SPC + "]+|" + SP + "+--no-pager)*" + SP +
            r"+commit([^\w-]|\Z)", run):
        return None

    # A leading "cd <dir> &&", or "git -C <dir> commit", decides which repo the commit went to. Match
    # the runnable text, so a commit message that names "git -C x commit" can't move the check.
    cwd = h.cwd()
    d = cd_target(run)
    if not d:
        m = re.search("git" + SP + "+-C" + SP + "+([^" + SPC + ";&|]+)" + SP + "+([^;&|]*" + SP + ")?commit" +
                      r"([^\w-]|\Z)", run)
        d = m.group(1) if m else ""
    cwd = resolve_dir(d, cwd, unquote=True)
    repo = sy.git_top(cwd)
    root = sy.find_root(repo) if repo else None
    if not root or sy.hook_off("verify", root):
        return None
    pkg = ""
    if root != repo:
        pkg = sy.rel(root, repo)
        if not (sy.workspace(root) and sy.package_of(root, pkg) is not None):
            return None
    if not sy.verify_configured(root, pkg) or not sy.has_quick(root, pkg):
        return None
    # A refused or failed commit leaves HEAD where it was. Run only when HEAD was committed in the last
    # 10 minutes (a slow pre-commit hook can take a while). After a refused commit that follows a recent
    # one, it still runs, on the uncommitted code: that costs seconds, and the result is still true.
    import time
    rc, ct = sy.git(["-C", repo, "log", "-1", "--format=%ct"])
    try:
        if rc != 0 or int(time.time()) - int(ct) > 600:
            return None
    except ValueError:
        return None

    # The hook has 180 seconds (hooks/hooks.json). The quick verify gets 170, so that it stops its own
    # test runners and servers in time, instead of leaving them running when Claude Code stops the hook.
    import subprocess
    limit = 170
    tool = os.path.join(PLUGIN, "bin", "shipinetics-verify")
    args = [tool, "quick"]
    if sy.WINDOWS:   # Windows runs no #! script: run it with the bash on PATH (Git Bash's, not WSL's)
        import shutil
        args = [shutil.which("bash") or "bash"] + args
    e = dict(os.environ)
    e.update({"SHIPINETICS_VERIFY_SOURCE": "commit", "SHIPINETICS_VERIFY_TIMEOUT": str(limit)})
    try:
        p = subprocess.run(args, cwd=repo, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT)
        rc, out = p.returncode, p.stdout.decode("utf-8", "replace").replace("\0", "").rstrip("\n")
    except OSError as err:
        rc, out = 127, str(err)
    if "already passed on this exact code" in out:
        return None
    log = os.path.join(sy.sy_dir(root), ".cache", "verify%s.log" % sy.key_suffix(pkg))
    # shipinetics-verify ends a run of the check with "<tier> failed (exit N)". Without that line, the
    # wrapper itself refused (no repo, no config). The exit code alone can't tell: make and many test
    # runners exit 2 on a failed test.
    if rc == 124 and re.search(r"(?m)^procs: the command ran longer than", out):
        text = ("shipinetics: the quick verify after this commit ran longer than %d s, so it was stopped, with every "
                "process that it started. The commit stays. Nothing was recorded. Run shipinetics-verify quick "
                "yourself, with a Bash timeout that is long enough." % limit)
    elif rc == 0:
        text = "shipinetics: the quick verify passed after this commit (recorded for this code)."
    elif not re.search(r"(?m)^shipinetics-verify: [a-z]* failed \(exit", out):
        text = "shipinetics: the quick verify after this commit could not run: " + _tail(out, 3, 1000, False)
    else:
        text = ("shipinetics: the quick verify FAILED after this commit (exit %d). The commit stays. Last lines of "
                "the output (full output: %s):\n%s\n\nWhat to do: if a failure is in a test of behaviour that this "
                "task changed or removed, and test-writer hasn't updated the tests yet, that is expected. Any other "
                "failure is yours to fix in the next step. A test that fails and then passes on a re-run is flaky, "
                "which is still a failure (shipinetics:testing). Don't re-run verify to get a pass."
                % (rc, log, _tail(out, 40, 4000, True)))
    return ("context", text)


# ---------------------------------------------------------------- main

HOOKS = {
    "guard-secrets": guard_secrets,
    "guard-edits": guard_edits,
    "guard-pr": guard_pr,
    "guard-installs": guard_installs,
    "verify-after-commit": verify_after_commit,
}


def main(argv):
    name = argv[1] if len(argv) > 1 else ""
    fn = HOOKS.get(name)
    if fn is None:
        sys.stderr.write("hooks.py: no hook named '%s'. The hooks: %s\n" % (name, " ".join(sorted(HOOKS))))
        return 2
    h = sy.Hook(sy.read_stdin())
    try:
        reply = fn(h)
    except Exception as err:   # a broken hook lets the action through, and says so
        sys.stderr.write("shipinetics: the %s hook failed: %s: %s\n" % (name, type(err).__name__, err))
        return 1 if h.harness == "claude" else 0
    if reply:
        kind, text = reply
        if kind == "context":
            sy.posttool_context(h.harness, text)
        else:
            sy.pretool_reply(h.harness, kind, text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
