"""pi-run, the root-owned launch guard Pi is exec'd through (bash, ADR 26)."""

import os
import subprocess
from pathlib import Path

import pytest

PI_RUN = Path(__file__).resolve().parents[2] / ".devcontainer/claude-sandbox/pi-run"


@pytest.mark.parametrize(
    "env",
    [{}, {"IS_SANDBOX": "1", "IS_SANDBOX_AGENT": "claude"}],
    ids=["unwrapped", "another-agents-session"],
)
def test_pi_run_refuses_outside_a_pi_session(env: dict[str, str]) -> None:
    done = subprocess.run(
        ["/bin/bash", str(PI_RUN)],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "Pi must be started through the sandboxed pi command" in done.stderr


@pytest.mark.parametrize("agent", ["pi", "t3"])
def test_pi_run_starts_for_pi_and_for_t3_code(agent: str, tmp_path: Path) -> None:
    real = tmp_path / "pi"
    real.write_text("#!/bin/sh\necho started\n")
    real.chmod(0o755)
    script = tmp_path / "pi-run"
    installed = "/usr/libexec/claude-sandbox/pi-dist/pi"
    text = PI_RUN.read_text()
    assert installed in text
    script.write_text(text.replace(installed, str(real)))
    done = subprocess.run(
        ["/bin/bash", str(script)],
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "IS_SANDBOX": "1",
            "IS_SANDBOX_AGENT": agent,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, "started\n")
