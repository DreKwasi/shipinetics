# The bin/verify template: tiers, parallel steps, failure output, changed-file scoping.
. "$(dirname "$0")/helpers.sh"
d="$scratch/vt"; mkdir -p "$d/bin"; cd "$d" || exit 1
python3 - "$SY/skills/setup/templates/bin/verify" "$d/bin/verify" <<'PY'
import re, sys
s = open(sys.argv[1]).read()
# Each slow quick step writes when it started and ended, so the test can check that they overlap
now = 'python3 -c "import time; print(time.time())"'
slow = lambda n: "%s >%s.start; sleep 2; %s >%s.end; echo %s" % (now, n, now, n, n)
fill = {"TYPECHECK_QUICK_CMD": slow("tq"), "UNIT_RELATED_CMD": slow("ur"),
        "LINT_CHANGED_CMD": 'f="$(changed "\\.ts$")"; [ -z "$f" ] && { echo none >lint.out; return 0; }; echo "$f" >lint.out',
        "LINT_CMD": "echo lint-out; [ ! -f FAIL ]"}
s = re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: fill.get(m.group(1), "true"), s)
open(sys.argv[2], "w").write(s)
PY
chmod +x bin/verify; echo x >a.ts; printf 'a.ts\nb.md\n' >list; printf 'b.md\n' >list2
out="$(SHIPINETICS_CHANGED_FILES=list bin/verify --quick)"; rc=$?
eq "quick tier passes" "$rc" 0
# Parallel: each step starts before the other ends. One after the other, the second starts only after
# the first ended. Load can only delay a start, so with 2-second steps this holds on a busy machine too.
overlap="$(python3 -c 'import sys
t = {n: [float(open(n + e).read()) for e in (".start", ".end")] for n in ("tq", "ur")}
print("yes" if max(t["tq"][0], t["ur"][0]) < min(t["tq"][1], t["ur"][1]) else "no %r" % t)' 2>&1)"
eq "quick steps run in parallel (their run times overlap)" "$overlap" "yes"
eq "changed() lists matching changed files" "$(cat lint.out)" "a.ts"
SHIPINETICS_CHANGED_FILES=list2 bin/verify --quick >/dev/null; eq "nothing relevant changed: step skips" "$(cat lint.out)" none
bin/verify --quick >/dev/null; eq "no list means check everything" "$(cat lint.out)" "__all__"
touch FAIL; out="$(bin/verify)"; rc=$?
eq "complete tier fails when a step fails" "$rc" 1
has "failing step's output is shown" "$out" "==> lint: FAILED"
has "failing step's log is shown" "$out" "lint-out"

# The unit-test gate example in the comment above check_unit_tests: a project copies it into its
# bin/verify. Take the function out of the comment and run it as bin/verify runs its steps, with a
# stand-in npx that writes the report each case asks for, and the plugin's known-failing.
u="$scratch/vu"; mkdir -p "$u/bin" "$u/stub" "$u/tmp" "$u/.shipinetics/.cache"; cd "$u" || exit 1
python3 - "$SY/skills/setup/templates/bin/verify" "$u/bin/verify" <<'PY'
import re, sys
s = open(sys.argv[1]).read()
lines = s.split("\n")
start = lines.index("#   check_unit_tests() {")
fn = "\n".join(l[4:] for l in lines[start:lines.index("#   }", start) + 1])
s = s.replace("check_unit_tests() { {{UNIT_TEST_CMD}}; }", fn)
open(sys.argv[2], "w").write(re.sub(r"\{\{[A-Z0-9_]+\}\}", "true", s))
PY
chmod +x bin/verify
cat >stub/npx <<'SH'
#!/bin/sh
# npx stand-in: logs the report path it got, then writes the report that $CASE asks for
for a in "$@"; do case "$a" in --outputFile=*) out="${a#--outputFile=}" ;; esac; done
echo "$out" >>"$NPX_LOG"
case "$CASE" in
  none) exit 1 ;;
  empty) : >"$out"; exit 1 ;;
  pass) echo '<testsuites><testsuite name="s"><testcase classname="cart" name="adds item"/></testsuite></testsuites>' >"$out" ;;
  fail) echo '<testsuites><testsuite name="s"><testcase classname="cart" name="adds item"><failure>boom</failure></testcase></testsuite></testsuites>' >"$out"; exit 1 ;;
esac
SH
chmod +x stub/npx
# unit_case <case>: run bin/verify with the stand-in npx; sets out and rc
unit_case() {
  rm -f "$u/npx.log"
  out="$(CASE="$1" NPX_LOG="$u/npx.log" TMPDIR="$u/tmp" PATH="$u/stub:$PATH" bin/verify 2>&1)"; rc=$?
}
# no_leftovers <case>: R5, the step's report folder was under TMPDIR, and nothing is left there
no_leftovers() {
  local r; r="$(head -n 1 "$u/npx.log")"
  case "$r" in "$u/tmp/"*) [ ! -e "$(dirname "$r")" ] && r=gone ;; esac
  eq "R5: $1: the step's report folder is a temporary folder, removed after the step" "$r" gone
  eq "R5: $1: no temporary folder of the step is left in TMPDIR" "$(ls -A "$u/tmp")" ""
}
echo '<testsuites><testsuite name="s"><testcase classname="cart" name="adds item"/></testsuite></testsuites>' \
  >.shipinetics/.cache/junit.xml
unit_case none
eq "R1: no report from the runner fails the step, also with an old passing report at the old path" "$rc" 1
has "R1: and the step says why" "$out" "no JUnit report"
no_leftovers "no report"
unit_case empty
eq "R2: an empty report fails the step" "$rc:$(echo "$out" | grep -c '==> unit tests: FAILED')" "1:1"
no_leftovers "empty report"
unit_case pass
eq "R3: a report with only passing tests passes the step" "$rc" 0
no_leftovers "passing report"
unit_case fail
eq "R4: a new failure fails the step after one re-run" "$rc:$(wc -l <"$u/npx.log" | tr -d ' ')" "1:2"
has "R4: the re-run names the failure" "$out" "failed again on a re-run"
no_leftovers "new failure"
done_testing
