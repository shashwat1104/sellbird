"""The served dashboard scripts must parse. One stray quote stops every screen."""

import shutil
import subprocess

import pytest

from yoisho_bd import server


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("build", [server.app_js, server.auth_js])
def test_served_script_parses(tmp_path, build):
    path = tmp_path / "served.js"
    path.write_text(build(), encoding="utf-8")
    result = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
