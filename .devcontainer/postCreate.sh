#!/usr/bin/env bash
# postCreate: run the installer. Idempotent so devcontainer
# rebuilds re-establish the shadow without re-downloading Claude.
#
# --here is required: this is the sandbox's OWN devcontainer, so the
# checkout being developed is exactly what should be installed. Without
# it `install` defaults to the newest release tag and every rebuild would
# quietly replace the branch under test with the last release.
set -euo pipefail

# WITH_T3: T3 Code's server is opt-in, and this devcontainer develops it.
WITH_T3=1 bash install --here

# Let T3 Code start Codex and Pi here too. Added to the installed conf, not
# to .devcontainer/claude-sandbox.conf: that file is the default every user
# gets, and theirs is Claude only. The install above writes a fresh conf, so
# a rebuild never repeats these lines.
printf 't3-agent = codex\nt3-agent = pi\n' >> /etc/claude-sandbox.conf
