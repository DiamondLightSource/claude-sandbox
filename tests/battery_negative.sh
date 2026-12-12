#!/usr/bin/env bash
# Proof that the battery can fail: removes one defence at a time from the
# installed package and expects the matching check, through a real launch, to
# go red. Run it INSIDE this repository's image, started as
# .github/workflows/container.yml starts it, with --cap-add NET_ADMIN (it adds
# an address for check 24 to try) and as a throwaway container: it edits the
# installed package.
#
# Not covered: check 26, whose defence is the kernel's, and check 27, which
# needs WSL.
set -euo pipefail
fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }

package="$(/usr/libexec/claude-sandbox/venv/bin/python -I -c \
    'import claude_sandbox, os; print(os.path.dirname(claude_sandbox.__file__))')"
saved="$(mktemp -d)"
cp "$package/shadow.py" "$package/jail.py" "$saved/"
git config --global user.name "Battery test"
git config --global user.email "battery-test@example.invalid"
# A private address the jail does not share, as a container bridge would be.
ip addr add 10.99.0.1/32 dev lo

verify() { claude-sandbox verify > "$saved/out" 2>&1; }

# edit FILE PYTHON-EXPRESSION: FILE's text `t` becomes the expression's value.
# Compiled files go too: they are matched by size and whole seconds only, and
# two edits can agree on both.
edit() {
    find "$package" -name __pycache__ -prune -exec rm -rf {} +
    /usr/libexec/claude-sandbox/venv/bin/python -I - "$package/$1" "$2" <<'PY'
import sys
path, expression = sys.argv[1:]
t = open(path).read()
new = eval(expression)
assert new != t, f"nothing to remove in {path}"
open(path, "w").write(new)
PY
}
restore() {
    cp "$saved/$1" "$package/$1"
    find "$package" -name __pycache__ -prune -exec rm -rf {} +
}
# without FILE CHECK PYTHON-EXPRESSION [DETAIL]: after the edit, expect CHECK
# red, for the reason DETAIL.
without() {
    edit "$1" "$3"
    if verify; then cat "$saved/out"; fail "the battery passed without: $3"; fi
    grep "\[FAIL\] $2 .*${4:-}" "$saved/out" \
        || { cat "$saved/out"; fail "check $2 did not fail for that: ${4:-}"; }
    restore "$1"
    pass "check $2 fails without its defence"
}

verify || { cat "$saved/out"; fail "the untouched sandbox does not pass"; }
grep -q '\[PASS\] 24 .* 1 of them not also' "$saved/out" \
    || { cat "$saved/out"; fail "check 24 did not try the private address"; }
pass "the untouched sandbox passes, private address included"
cp "$package/bwrap.py" "$saved/"
without bwrap.py 03 't.replace("\"--clearenv\"]", "\"--clearenv\", \"--ro-bind\", \"/etc\", home + \"/my leak\"]")' '\$HOME entries: my leak'
# What the session itself makes in its temporary home is not a leak.
edit bwrap.py 't.replace("\"--clearenv\"]", "\"--clearenv\", \"--dir\", home + \"/made here\"]")'
verify || { cat "$saved/out"; fail "a folder made in the session fails the battery"; }
restore bwrap.py
pass "a folder made in the session is accepted"
# A whole host directory in place of the few entries a session gets.
mkdir -p /opt/leak/gcloud /opt/leak/skills
for dir in .config .agents; do
    without bwrap.py 03 "t.replace('\"--clearenv\"]', '\"--clearenv\", \"--ro-bind\", \"/opt/leak\", home + \"/$dir\"]')" "\\$dir entries: gcloud"
done
without shadow.py 23 't.replace("\"--seccomp\", SECCOMP_FD, ", "")'
without jail.py 24 't.replace("BLACKHOLES = (\"10.0.0.0/8\", ", "BLACKHOLES = (")'
without shadow.py 25 't.replace("command = \"exec -c \"", "command = \"\"")'
verify || fail "the restored sandbox does not pass"
