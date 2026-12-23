"""sanitize: the text of a command minus the parts that the guards shouldn't judge.

Ported rule for rule from the perl script that scripts/lib.sh had (sy_sanitize). Both modes turn complete
reads of safe variables into SAFE_ENV. cmd mode (a Bash command) also drops heredoc bodies that can't
run, the inert pattern of grep, egrep, fgrep, git grep and rg, and printenv of safe names. gate mode
(for the PR gate, the install gate and the verify after a commit) drops text only from three known
command shapes: a note written with cat, a list of git steps, and a search. Whenever it can't be sure
that text is inert, it leaves the text in, so the guards judge it.

The regexes use re.ASCII, so \\s, \\w and \\d mean what they mean in perl on bytes.
"""

import re

A = re.ASCII
ID = r"[A-Za-z_][A-Za-z0-9_]*"

# A heredoc body is dropped only when bash can't run any of it: the command is a plain "cat > file",
# "cat >> file" or "tee [-a] file" alone on its line (no quotes, comments, pipes, substitutions or
# other commands around it), the file isn't a device and isn't named anywhere else in the command (so
# it isn't run afterwards), and the body can't expand: the delimiter is quoted, or the body has no $,
# ` or \.
_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(?:'(" + ID + r")'|\"(" + ID + r")\"|\\(" + ID + r")|(" + ID +
                      r"))(?=[\s;&|<>()]|$)", A)
_WRITER = re.compile(r"""^\s*(?:cat\s*>>?\s*([^\s<>&|;()'"`$#]+)|tee(?:\s+-a)?\s+([^\s<>&|;()'"`$#-][^\s<>&|;()'"`$#]*))\s*$""", A)
_EXPANDS = re.compile(r"[$`\\]")


def heredocs(text):
    out, pending = [], []
    for line in text.split("\n"):
        if pending:
            h = pending[0]
            cmp = re.sub(r"^\t+", "", line) if h["dash"] else line
            if cmp == h["delim"]:
                pending.pop(0)
                inert = h["quoted"] or not any(_EXPANDS.search(b) for b in h["body"])
                out.extend([""] * len(h["body"]) if (h["drop"] and inert) else h["body"])
                out.append(line)
            else:
                h["body"].append(line)
            continue
        out.append(line)
        for m in _HEREDOC.finditer(line):
            delim = next(g for g in m.groups()[1:] if g is not None)
            h = {"dash": m.group(1), "delim": delim, "quoted": m.group(5) is None, "body": [], "drop": False}
            cmd = line[:m.start()] + " " + line[m.end():]
            w = _WRITER.match(cmd)
            if w:
                f = w.group(1) if w.group(1) is not None else w.group(2)
                base = re.sub(r".*/", "", f, count=1)
                mentions = len(re.findall(re.escape(base), text))
                if not f.startswith("/dev/") and mentions == 1:
                    h["drop"] = True
            pending.append(h)
    for h in pending:   # unterminated: keep everything
        out.extend(h["body"])
    return "\n".join(out)


def tokens(s):
    """[type, text] pairs: 'w' (word), 'sp' (blanks) or 's' (separator)."""
    tok = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in " \t":
            j = i
            while j < n and s[j] in " \t":
                j += 1
            tok.append(["sp", s[i:j]])
            i = j
            continue
        if s[i:i + 2] == "$(":
            tok.append(["s", "$("])
            i += 2
            continue
        if c in ";&|()`\n<>":
            tok.append(["s", c])
            i += 1
            continue
        j = i
        while j < n:
            d = s[j]
            if d in " \t;&|()`\n<>" or s[j:j + 2] == "$(":
                break
            if d == "'":
                k = s.find("'", j + 1)
                j = n if k < 0 else k + 1
                continue
            if d == "$" and s[j + 1:j + 2] == "'":   # $'...' with backslash escapes
                k = j + 2
                while k < n and s[k] != "'":
                    if s[k] == "\\":
                        k += 1
                    k += 1
                j = k + 1 if k < n else n
                continue
            if d == '"':
                k = j + 1
                while k < n and s[k] != '"':
                    if s[k] == "\\":
                        k += 1
                    k += 1
                j = k + 1 if k < n else n
                continue
            j += 2 if d == "\\" else 1
        tok.append(["w", s[i:j]])
        i = j
    return tok


def unquote(w):
    r, k = re.subn(r"^'(.*)'$", lambda m: m.group(1), w, count=1, flags=re.S)
    if k:
        return r
    return re.sub(r'^"(.*)"$', lambda m: m.group(1), w, count=1, flags=re.S)


_OPTS = {
    "grep": {
        "arg": set("-A -B -C -m -d -D --context --after-context --before-context --max-count --include --exclude "
                   "--exclude-dir --devices --directories --label".split()),
        "flag": set("-r -R -n -i -l -L -c -v -w -x -o -q -s -h -H -E -F -G -P -a -I -z -Z -b -U -T --recursive "
                    "--dereference-recursive --line-number --ignore-case --files-with-matches --files-without-match "
                    "--count --invert-match --word-regexp --line-regexp --only-matching --quiet --silent --no-messages "
                    "--no-filename --with-filename --extended-regexp --fixed-strings --basic-regexp --perl-regexp "
                    "--text --null --null-data --byte-offset --binary --initial-tab --line-buffered --color".split()),
    },
    "rg": {
        "arg": set("-A -B -C -m -g -t -T -j -M -E -r -d --context --after-context --before-context --max-count --glob "
                   "--iglob --type --type-not --threads --max-columns --encoding --replace --max-depth --pre "
                   "--pre-glob --sort --sortr --type-add --max-filesize".split()),
        "flag": set("-n -i -S -s -l -c -v -w -x -o -q -u -uu -uuu -L -H -I -N -F -U -a -z -0 -p --line-number "
                    "--ignore-case --smart-case --case-sensitive --files-with-matches --files-without-match --count "
                    "--invert-match --word-regexp --line-regexp --only-matching --quiet --unrestricted --follow "
                    "--with-filename --no-filename --no-line-number --fixed-strings --multiline --text --hidden "
                    "--no-ignore --no-heading --heading --json --vimgrep --stats --pretty --color --null".split()),
    },
}


def search_patterns(s):
    """Blank the pattern of each grep, egrep, fgrep, git grep and rg, when the shell can't run
    anything in it: all in single quotes, or without $, ` and \\. Any option this doesn't know stops
    the stripping for that command."""
    tok = tokens(s)
    seg = []
    for k in range(len(tok) + 1):
        if k < len(tok) and tok[k][0] != "s":
            if tok[k][0] == "w":
                seg.append(k)
            continue
        w, seg = seg, []
        while w and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", unquote(tok[w[0]][1])) or
                     re.match(r"^(sudo|command|time|nohup|exec)$", tok[w[0]][1])):
            w = w[1:]
        if not w:
            continue
        cmd = re.sub(r".*/", "", unquote(tok[w[0]][1]), count=1)
        if cmd == "git" and len(w) > 1 and tok[w[1]][1] == "grep":
            w = w[1:]
            tool = "grep"
        elif re.match(r"^[ef]?grep$", cmd):
            tool = "grep"
        elif cmd == "rg":
            tool = "rg"
        else:
            continue
        w = w[1:]
        arg, flag = _OPTS[tool]["arg"], _OPTS[tool]["flag"]
        blank, pattern_given, only_pos, ok = [], False, False, True
        a = 0
        while a < len(w):
            u = unquote(tok[w[a]][1])
            if not only_pos and u == "--":
                only_pos = True
                a += 1
                continue
            if not only_pos and re.match(r"^-.", u):
                if u in ("-e", "--regexp"):
                    blank += [a, a + 1]
                    pattern_given = True
                    a += 2
                    continue
                if re.match(r"^(?:-e.|--regexp=)", u):
                    blank.append(a)
                    pattern_given = True
                    a += 1
                    continue
                if u in ("-f", "--file"):
                    pattern_given = True
                    a += 2
                    continue
                if re.match(r"^(?:-f.|--file=)", u):
                    pattern_given = True
                    a += 1
                    continue
                if re.match(r"^--[\w-]+=", u, A):
                    a += 1
                    continue
                if u in arg:
                    a += 2
                    continue
                if u in flag:
                    a += 1
                    continue
                m = re.match(r"^-([A-Za-z0-9]+)$", u)
                if m and all(("-" + ch) in flag for ch in m.group(1)):   # a cluster of flags
                    a += 1
                    continue
                ok = False
                break
            if not pattern_given:
                blank.append(a)
                pattern_given = True
            a += 1
        if not ok:
            continue
        for a in blank:
            if a >= len(w):
                continue
            raw = tok[w[a]][1]
            if re.match(r"^'[^']*'$", raw) or not _EXPANDS.search(raw):
                tok[w[a]][1] = ""
    return "".join(t[1] for t in tok)


# ---------------------------------------------------------------- gate mode
# It drops text only when the whole command has one of three known shapes, and leaves every other
# command whole. Any doubt keeps the text, so the gate judges it.
#   1. A note: cat > <file>.md|.txt|.rst|.adoc <<'X' with a quoted delimiter. Its body goes. Plain cd
#      and git steps (shape 2) may follow.
#   2. Commits: plain cd and git steps joined by ;, && or new lines. A commit message that can't
#      expand goes.
#   3. A search: one grep, egrep, fgrep, rg or git grep, piped only into commands that print. The
#      pattern goes.

def closed_quotes(w):
    """True if every quote in the word closes."""
    x = re.sub(r"""'[^']*'|"(?:[^"\\]|\\.)*\"""", "", w, flags=re.S)
    return not re.search(r"""['"]""", x)


def plain_word(w):
    """A word with nothing for the shell to do: no $, ` or \\, no new line, no comment, closed quotes."""
    return not re.search(r"[$`\\\n]", w) and not w.startswith("#") and closed_quotes(w)


_CAT_SUB = re.compile(r"""^"\$\(\s*cat\s*<<(-?)\s*'([A-Za-z_][A-Za-z0-9_]*)'[ \t]*\n(.*?)\n(\t*)\2\n(.*)$""", re.S | A)


def inert_word(w):
    """A word that the shell can't expand: all in single quotes, no $, ` or \\ at all, or
    "$(cat <<'X' ... X)" whose quoted delimiter stops the body from expanding."""
    if w.startswith("#") or not closed_quotes(w):
        return False
    if re.match(r"^'[^']*'$", w) or not _EXPANDS.search(w):
        return True
    m = _CAT_SUB.match(w)
    if m:
        dash, body, tabs, rest = m.group(1), m.group(3), m.group(4), m.group(5)
        if (dash or tabs == "") and re.match(r'^\s*\)"$', rest, A) and not _EXPANDS.search(body):
            return True
    return False


# The options that each allowed git step may take. Anything else fails the shape: some git options
# write files or run programs.
_GIT_OPTS = {
    "add": re.compile(r"^(?:-A|--all|-u|--update|-N|--intent-to-add|-f|--force|-v|--verbose)$"),
    "commit": re.compile(r"^(?:-a|--all|-q|--quiet|-s|--signoff|--allow-empty|--amend|--no-edit|--no-verify|-n|-v|--verbose)$"),
    "push": re.compile(r"^(?:-u|--set-upstream|-q|--quiet|--tags|--follow-tags|--force-with-lease|-f|--force|--no-verify)$"),
    "status": re.compile(r"^(?:-s|--short|-b|--branch|--porcelain(?:=v[12])?|-u(?:no|normal|all)?)$"),
    "diff": re.compile(r"^(?:--stat|--name-only|--name-status|--cached|--staged|--check|--shortstat|--no-color)$"),
    "log": re.compile(r"^(?:-\d+|-n|--oneline|--stat|--graph|--decorate|--no-decorate|--(?:format|pretty)=.*|--max-count=\d+|--no-color)$", re.S | A),
    "show": re.compile(r"^(?:--stat|--name-only|--name-status|--oneline|-s|--no-patch|--(?:format|pretty)=.*|--no-color)$", re.S),
    "fetch": re.compile(r"^(?:-q|--quiet|--prune|-p|--tags|--all)$"),
    "pull": re.compile(r"^(?:-q|--quiet|--rebase|--ff-only|--no-rebase)$"),
}

# The options that a command after a search may take. They only print.
_SINKS = {
    "head": re.compile(r"^(?:-[nc]?\d*|\d+)$", A),
    "tail": re.compile(r"^(?:-[nc]?\d*|\d+)$", A),
    "wc": re.compile(r"^-[lwcm]+$"),
    "sort": re.compile(r"^(?:-[nrufbd]+|-k[\d.,]+)$", A),
    "uniq": re.compile(r"^-[cud]+$"),
    "cut": re.compile(r"""^(?:-[fc][\d,-]+|-[fc]|[\d,-]+|-d.?|'.'|"[^"\\$`]")$""", A),
    "tr": re.compile(r"""^(?:-[dsc]+|'[^']*'|"[^"\\$`]*"|[A-Za-z0-9:\[\]-]+)$"""),
}


def gate_commits(s):
    """Shape 2. The text without its inert commit messages, or None if it isn't the shape."""
    tok = tokens(s)
    segs, cur = [], []
    for i, (typ, x) in enumerate(tok):
        if typ == "s":
            if x not in (";", "&", "\n"):
                return None
            if cur:
                segs.append(cur)
            cur = []
            continue
        if typ == "w":
            cur.append(i)
    if cur:
        segs.append(cur)
    if not segs:
        return None
    blank = []
    for w in segs:
        first = tok[w[0]][1]
        if first == "cd":
            if not (len(w) == 2 and plain_word(tok[w[1]][1])):
                return None
            continue
        if first != "git":
            return None
        a = 1
        while a < len(w) and re.match(r"^(?:-C|--no-pager)$", tok[w[a]][1]):
            if tok[w[a]][1] == "-C":
                if not (a + 1 < len(w) and plain_word(tok[w[a + 1]][1])):
                    return None
                a += 2
            else:
                a += 1
        if not (a < len(w) and tok[w[a]][1] in _GIT_OPTS):
            return None
        sub = tok[w[a]][1]
        after_dashes = False
        i = a + 1
        while i < len(w):
            raw = tok[w[i]][1]
            if not after_dashes and raw == "--":
                after_dashes = True
                i += 1
                continue
            if sub == "commit" and not after_dashes:
                if raw == "--message" or re.match(r"^-[aqsnv]*m$", raw):
                    if not (i + 1 < len(w) and inert_word(tok[w[i + 1]][1])):
                        return None
                    blank.append(w[i + 1])
                    i += 2
                    continue
                m = re.match(r"^(?:--message=|-m)(.+)$", raw, re.S)
                if m:
                    if not inert_word(m.group(1)):
                        return None
                    blank.append(w[i])
                    i += 1
                    continue
            if not plain_word(raw):
                return None
            if not after_dashes and raw.startswith("-") and not _GIT_OPTS[sub].search(raw):
                return None
            i += 1
    for b in blank:
        tok[b][1] = ""
    return "".join(t[1] for t in tok)


_NOTE = re.compile(r"\A[ \t]*cat[ \t]*>>?[ \t]*([A-Za-z0-9_./-]+\.(?:md|txt|rst|adoc))[ \t]*<<(-?)[ \t]*'([A-Za-z_][A-Za-z0-9_]*)'([^\n]*)\n")


def gate_note(s):
    """Shape 1. The text without the note's body, or None if it isn't the shape."""
    m = _NOTE.match(s)
    if not m:
        return None
    f, dash, delim, tail = m.groups()
    rest_text = s[m.end():]
    lines = rest_text.split("\n") if rest_text else []
    k = None
    for j, line in enumerate(lines):
        if dash:
            line = re.sub(r"^\t+", "", line)
        if line == delim:
            k = j
            break
    if k is None:
        return None
    rest = "\n".join(lines[k + 1:])
    out = "cat > %s\n" % f
    if re.search(r"\S", tail, A):
        t = re.match(r"^[ \t]*(?:&&|;)[ \t]*(\S.*)$", tail, A)
        if not t:
            return None
        r = gate_commits(t.group(1))
        if r is None:
            return None
        out += r + "\n"
    if re.search(r"\S", rest, A):
        r = gate_commits(rest)
        if r is None:
            return None
        out += r
    return out


def gate_search(s):
    """Shape 3. The text without the search pattern, or None if it isn't the shape."""
    s = re.sub(r"[ \t]+2>/dev/null(?=[ \t|]|$)", "", s)
    tok = tokens(s)
    stages, cur, prev = [], [], None
    for i, (typ, x) in enumerate(tok):
        if typ == "s":
            if not (x == "|" and prev != "|"):
                return None
            stages.append(cur)
            cur = []
            prev = "|"
            continue
        if typ == "w":
            prev = None
            cur.append(i)
    stages.append(cur)
    if any(not st for st in stages):
        return None
    first, sinks = stages[0], stages[1:]
    cmd = tok[first[0]][1]
    if not (re.match(r"^(?:[ef]?grep|rg)$", cmd) or (cmd == "git" and len(first) > 1 and tok[first[1]][1] == "grep")):
        return None
    for st in sinks:
        words = [tok[i][1] for i in st]
        ok = _SINKS.get(words[0])
        if not ok:
            return None
        for a in words[1:]:
            if not (plain_word(a) and ok.search(a)):
                return None
    return search_patterns(s)


def gate_text(t):
    if "\r" in t:
        return t
    s = re.sub(r"\n+\Z", "", t)
    for shape in (gate_note, gate_commits, gate_search):
        r = shape(s)
        if r is not None:
            return r
    return t


_ACC = r"(?:process\.env|import\.meta\.env|Deno\.env|Bun\.env|os\.environ|ENV)"
_LIT = r"""(?:"[^"\\$`]*"|'[^'\\]*'|-?[0-9][0-9.]*|None|nil|null|undefined|true|false)"""


def sanitize(mode, names, t):
    """The text without what the guards shouldn't judge (see the module docstring)."""
    n = "|".join(re.escape(x) for x in (names or "").split() if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", x))
    if mode == "gate":
        t = gate_text(t)
    if mode == "cmd":
        t = search_patterns(heredocs(t))
        if n:
            t = re.sub(r"(?<![\w-])printenv((?:[ \t]+(?:" + n + r"))+)(?=[ \t]*(?:$|[;&|>)\n]))", ":", t, flags=A)
    if n:
        # Only whole reads: the accessor, the safe name, and the closing bracket, with at most a plain
        # literal as the default. Anything more stays visible.
        t = re.sub(_ACC + r"\.(?:" + n + r")(?![\w(\[])", "SAFE_ENV", t, flags=A)
        t = re.sub(_ACC + r"""\s*\[\s*(["'])(?:""" + n + r""")\1\s*\]""", "SAFE_ENV", t, flags=A)
        t = re.sub(_ACC + r"""\.(?:get|fetch)\s*\(\s*(["'])(?:""" + n + r""")\1\s*(?:,\s*""" + _LIT + r"""\s*)?\)""",
                   "SAFE_ENV", t, flags=A)
        t = re.sub(r"""(?:os\.getenv|os\.Getenv|os\.LookupEnv|std::env::var|env::var|System\.getenv|getenv)\s*\(\s*(["'])(?:"""
                   + n + r""")\1\s*(?:,\s*""" + _LIT + r"""\s*)?\)""", "SAFE_ENV", t, flags=A)
    return t
