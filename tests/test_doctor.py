import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def test_sdk_free_check_opens_project_without_leaking_contents():
    contents = (
        b'<RSLogix5000Content SoftwareRevision="38.00" TargetType="Controller">'
        b'<Controller Name="PrivateControllerName" />'
        b"</RSLogix5000Content>"
    )
    with TemporaryDirectory() as directory:
        project = Path(directory) / "PrivateProjectName.L5X"
        project.write_bytes(contents)

        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "logix_project_mcp.doctor",
                "--project",
                str(project),
            ],
            capture_output=True,
            encoding="utf-8",
            env=dict(os.environ, LOGIX_DIAGNOSTIC_TEST_VALUE="PrivateEnvironmentValue"),
            timeout=25,
            check=False,
        )

        diagnostics = result.stdout + result.stderr
        assert result.returncode == 0, diagnostics
        assert "[PASS] MCP SDK-free launch" in diagnostics
        assert "38.00" in diagnostics
        assert "SDK service" not in diagnostics
        for value in ("PrivateProjectName", "PrivateControllerName", "PrivateEnvironmentValue"):
            assert value not in diagnostics
        assert project.read_bytes() == contents
