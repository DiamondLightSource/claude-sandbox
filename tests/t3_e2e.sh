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
        # T3 asks each agent for its state: Codex is off here, and says so.
        for _ in $(seq 30); do
            if grep -qs 'Codex is off in T3 Code' "$HOME/.t3/caches/codex.json"; then
                pass "an agent that is off says so in T3 Code"
                exit 0
            fi
            sleep 1
        done
        fail "T3 Code did not ask Codex, or started it"
    fi
    sleep 1
done
cat "$log"
fail "no page on the relayed port"
