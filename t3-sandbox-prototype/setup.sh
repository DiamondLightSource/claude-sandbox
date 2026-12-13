#!/usr/bin/env bash
# Fetch the prototype's private Node (PyPI) and devcontainer CLI (npm) into
# ~/.cache/t3-sandbox-prototype. Nothing is installed on the host; delete that
# folder to undo it.
set -euo pipefail
tools="${T3PROTO_TOOLS:-$HOME/.cache/t3-sandbox-prototype}"
mkdir -p "$tools/cli"
# Its own Python: RHEL 8 has only 3.6.
uv venv -q --clear --managed-python --python 3.13 "$tools/venv"
uv pip install -q --python "$tools/venv/bin/python" nodejs-wheel-binaries==24.19.0
# That Python does not look where RHEL keeps the certificates it trusts.
rhel=/etc/pki/tls/certs/ca-bundle.crt
[ ! -r "$rhel" ] || export SSL_CERT_FILE="${SSL_CERT_FILE:-$rhel}"
"$tools/venv/bin/python" -I - "$tools/cli" <<'PY'
import base64, hashlib, io, json, sys, tarfile, urllib.request as u
d = json.load(u.urlopen("https://registry.npmjs.org/@devcontainers%2fcli/0.92.0"))["dist"]
data = u.urlopen(d["tarball"]).read()
got = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
assert got == d["integrity"], "the devcontainer CLI's checksum does not match"
tarfile.open(fileobj=io.BytesIO(data)).extractall(sys.argv[1], filter="data")
PY
echo "ready. In your project: $tools/venv/bin/python $(cd "$(dirname "$0")" && pwd)/launch.py"
