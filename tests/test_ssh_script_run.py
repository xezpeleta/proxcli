"""Run the generated setup script in bash, with fake pvesh and pveum commands."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time

import pytest

from proxmox.cli.main import main
from proxmox.ssh.runner import SshResult, parse_setup_output
from proxmox.ssh.script import SetupSpec, generate_manual_commands, generate_setup_script

pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")

REFUSED = "token policy requires an expiration date"
PVESH = f"""#!/usr/bin/env bash
echo "$*" >> "$CALLS"
if [ "$1" = get ]; then [ "$EXISTS" = 1 ]; exit; fi
if [ "$POLICY" = 1 ] && [[ "$*" != *--expire* ]]; then
  echo '{REFUSED}' >&2; exit 2
fi
echo '{{"value":"the-secret"}}'
"""


def _run(tmp_path, script: str, *, exists=False, policy=False):
    for name, body in {"pvesh": PVESH, "pveum": "#!/usr/bin/env bash\n"}.items():
        (tmp_path / name).write_text(body)
        (tmp_path / name).chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    env = {
        **os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CALLS": str(calls),
        "EXISTS": str(int(exists)), "POLICY": str(int(policy)),
    }
    res = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, env=env, timeout=20)
    return res, calls.read_text()


def _spec(**kw):
    return SetupSpec("root@pam", "proxcli", roles={"r": "p"}, acls=[("/", "r")], **kw)


def _expire(calls: str) -> float:
    return float(calls.split("--expire ")[1].split()[0])


@pytest.mark.parametrize("regenerate", [False, True])
def test_expiration(tmp_path, regenerate):
    script = generate_setup_script(_spec(expire_days=90, regenerate=regenerate))
    res, calls = _run(tmp_path, script, exists=regenerate, policy=True)
    result = parse_setup_output(res.stdout)
    assert result.ok
    assert result.token_secret == "the-secret"
    assert _expire(calls) == pytest.approx(time.time() + 90 * 86400, abs=60)


def test_no_expiration_by_default(tmp_path):
    res, calls = _run(tmp_path, generate_setup_script(_spec()))
    assert parse_setup_output(res.stdout).ok
    assert "--expire" not in calls


@pytest.mark.parametrize("regenerate", [False, True])
def test_refused_token_tells_why(tmp_path, regenerate):
    script = generate_setup_script(_spec(regenerate=regenerate))
    res, _ = _run(tmp_path, script, exists=regenerate, policy=True)
    result = parse_setup_output(res.stdout)
    assert result.done
    assert not result.ok
    assert result.token_error == REFUSED


def test_manual_commands_run(tmp_path):
    res, calls = _run(tmp_path, generate_manual_commands(_spec(expire_days=7)), policy=True)
    assert "the-secret" in res.stdout
    assert _expire(calls) == pytest.approx(time.time() + 7 * 86400, abs=60)


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_auth_setup_ends_with_1_when_the_token_is_refused(tmp_path, monkeypatch, capsys, flags):
    def run_script(self, script, **kwargs):
        res, _ = _run(tmp_path, script, policy=True)
        return SshResult(res.returncode, res.stdout, res.stderr)

    monkeypatch.setattr("proxmox.cli.auth.SshRunner.run_script", run_script)
    monkeypatch.setattr("sys.argv", ["proxmox", *flags])
    with pytest.raises(SystemExit) as exc:
        main([*flags, "auth", "setup", "--auto", "--host", "h", "--non-interactive", "--no-write"])
    assert exc.value.code == 1
    captured = capsys.readouterr()
    text = json.loads(captured.out)["error"] if flags else captured.err
    assert REFUSED in text
    assert "--expire-days" in text


@pytest.mark.parametrize("days", ["0", "-1", "x"])
def test_invalid_days(days):
    with pytest.raises(SystemExit) as exc:
        main(["auth", "setup", "--dry-run", "--expire-days", days])
    assert exc.value.code == 2
