#!/usr/bin/env bash
# T3 Code's server through a real launch: the battery in its jail, then the
# page through the relayed port. Run it INSIDE an image built WITH_T3=1,
# started as .github/workflows/container.yml starts it.
set -euo pipefail
fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }

git config --global user.name "T3 test"
git config --global user.email "t3-test@example.invalid"
claude-sandbox verify --agent t3 || fail "the battery in T3 Code's jail"
pass "the battery in T3 Code's jail"
# This container's /proc has no masks, so every agent's jail must bring them.
claude-sandbox verify --agent claude || fail "the battery in Claude's jail here"
pass "the battery in Claude's jail, in the same container"
# The other agents' folders only join on request.
CLAUDE_SANDBOX_T3_AGENTS="codex pi" claude-sandbox verify --agent t3 \
    || fail "the battery in T3 Code's jail with Codex and Pi"
pass "the battery in T3 Code's jail with Codex and Pi"
# Nor does T3 Code know of them before: it would write commit messages with an
# agent that cannot start.
allowed() { t3 policy show | sed -n '/"allowedDrivers"/,/]/p' | tr -d '[:space:]'; }
[ "$(allowed)" = '"allowedDrivers":["claudeAgent"],' ] || fail "the policy: $(allowed)"
export CLAUDE_SANDBOX_T3_AGENTS=codex
[ "$(allowed)" = '"allowedDrivers":["claudeAgent","codex"],' ] \
    || fail "the policy with Codex: $(allowed)"
pass "T3 Code's policy allows the agents that are on"
# T3 Code checks the setting's name and value when it reads the policy.
default() { t3 policy show | sed -n 's/.*defaultRuntimeMode = "\([a-z-]*\)".*/\1/p'; }
for agents in '' codex 'codex pi'; do
    [ "$(CLAUDE_SANDBOX_T3_AGENTS=$agents default)" = auto ] \
        || fail "with '$agents' the default is not Auto"
done
pass "Auto is the default for new threads"

# Codex puts each command in a sandbox of its own, which Auto needs. Through
# T3 Code's jail: the probe stands in for the battery, the one command that a
# launch runs in place of the server.
battery=/usr/libexec/claude-sandbox/verify-sandbox-battery.sh
cp -p "$battery" /tmp/battery
cat > "$battery" <<'PROBE'
echo "ran as $(id -u) $(id -un)"
unshare -U true || { echo "the host refuses"; exit; }
/usr/libexec/claude-sandbox/codex-dist/bin/codex sandbox \
    -c 'sandbox_mode="workspace-write"' -- bash -c '
    touch inner && echo "wrote the project"
    touch ~/.codex/inner 2>/dev/null || echo "kept out of Codex"
    touch ~/.claude/inner 2>/dev/null || echo "kept out of Claude"
    (exec 3<>/dev/tcp/1.1.1.1/443) 2>/dev/null || echo "no network"'
PROBE
said="$(timeout 60 claude-sandbox verify --agent t3 < /dev/null | tr -d '\r')" || true
cp -p /tmp/battery "$battery"
expect() { grep -qx "$1" <<<"$said" || fail "Codex's sandbox: no '$1' in: $said"; }
expect "ran as 1000 root"
if grep -qx "the host refuses" <<<"$said"; then
    # Ubuntu 26.04 gives bwrap an AppArmor profile that allows none inside it.
    pass "Codex's own sandbox: not tried, the host allows none inside the jail"
else
    for line in "wrote the project" "kept out of Codex" "kept out of Claude" "no network"; do
        expect "$line"
    done
    pass "Codex's own sandbox runs in T3 Code's jail"
fi

log="$(mktemp)"
# Its own session, so that stopping it stops all of it. The server exits when
# its input closes, so hold that open.
setsid bash -c 'sleep 120 | t3 --port 3775' > "$log" 2>&1 &
server=$!
trap 'kill -- "-$server" 2>/dev/null || true' EXIT
for _ in $(seq 60); do
    if page="$(curl -fsS -m 5 http://127.0.0.1:3775/ 2>/dev/null)" \
            && grep -qi '<html' <<<"$page"; then
        pass "the page answers on the relayed port"
        if t3 --port 3775 < /dev/null > "$log.second" 2>&1; then
            fail "a second server took the same port"
        fi
        grep -q 'cannot use 127.0.0.1:3775' "$log.second" \
            || { cat "$log.second"; fail "the second server gave another reason"; }
        pass "a second server on the port is refused"
        # T3 asks each agent for its version: Codex is on here.
        for _ in $(seq 30); do
            if grep -Eqs '"version": *"[0-9]' "$HOME/.t3/caches/codex.json"; then
                pass "T3 Code starts Codex when it is on"
                exit 0
            fi
            sleep 1
        done
        cat "$HOME/.t3/caches/codex.json" || true
        fail "T3 Code did not start Codex"
    fi
    sleep 1
done
cat "$log"
fail "no page on the relayed port"
