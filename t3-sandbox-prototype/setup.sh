#!/usr/bin/env bash
# Fetch the prototype's private Node (PyPI) and devcontainer CLI (npm) into
# ~/.cache/t3-sandbox-prototype. Nothing is installed on the host; delete that
# folder to undo it.
set -euo pipefail
tools="${T3PROTO_TOOLS:-$HOME/.cache/t3-sandbox-prototype}"
mkdir -p "$tools/cli"
uv venv -q --clear "$tools/venv"
uv pip install -q --python "$tools/venv/bin/python" nodejs-wheel-binaries==24.19.0
python3 -I - "$tools/cli" <<'PY'
import base64, hashlib, io, json, sys, tarfile, urllib.request as u
d = json.load(u.urlopen("https://registry.npmjs.org/@devcontainers%2fcli/0.92.0"))["dist"]
data = u.urlopen(d["tarball"]).read()
got = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
assert got == d["integrity"], "the devcontainer CLI's checksum does not match"
tarfile.open(fileobj=io.BytesIO(data)).extractall(sys.argv[1], filter="data")
PY
echo "ready: $tools"
