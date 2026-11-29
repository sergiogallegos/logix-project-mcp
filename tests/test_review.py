import asyncio
import hashlib
import io
import json
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from test_documentation import EXPECTED, OPERATIONS, PROJECT

from logix_project_mcp.documentation import stage_documentation_copy
from logix_project_mcp.project import (
    ProjectReadError,
    ProjectSnapshot,
    controller_from_l5x,
    parse_l5x_bytes,
)
from logix_project_mcp.proposals import canonical_json, create_proposal
from logix_project_mcp.review import approval_path_for, check_approval, main, review_artifact
from logix_project_mcp.selection import ProjectSelection


async def fixture(folder):
    source = folder / "Source.L5X"
    source.write_bytes(PROJECT)
    selection = ProjectSelection(source)
    root = parse_l5x_bytes(PROJECT)
    proposal = create_proposal(
        selection,
        ProjectSnapshot(root, controller_from_l5x(root), hashlib.sha256(PROJECT).hexdigest()),
        OPERATIONS,
    )
    receipt = await stage_documentation_copy(
        selection, lambda: selection, folder, "Reviewed.L5X", proposal, proposal["approval_id"]
    )
    return selection, proposal, receipt, Path(receipt["path"])


@pytest.mark.anyio
async def test_check_binds_sidecar_to_retained_review_and_current_files(subtests):
    with TemporaryDirectory() as directory:
        selection, proposal, receipt, artifact = await fixture(Path(directory).resolve())
        sidecar = approval_path_for(artifact)

        def current():
            return selection

        with pytest.raises(ProjectReadError):
            await check_approval(selection, current, artifact, "0" * 64)
        assert not sidecar.exists()
        record = await review_artifact(
            selection, current, artifact, proposal, receipt, lambda _: True
        )
        review_id = record["review_id"]
        original = sidecar.read_bytes()
        with pytest.raises(ValueError, match="retained review ID"):
            await check_approval(selection, current, artifact, "0" * 64)
        other = artifact.with_name("Another.L5X")
        other.write_bytes(artifact.read_bytes())
        approval_path_for(other).write_bytes(original)
        with pytest.raises(ValueError, match="selected paths"):
            await check_approval(selection, current, other, review_id)
        for change in (
            {"unknown": True},
            {"decision": "declined"},
            {"approval_path": "other"},
            {"artifact": {**record["artifact"], "source": {**proposal["source"], "path": "other"}}},
        ):
            with subtests.test(change=change):
                sidecar.write_bytes(canonical_json({**record, **change}))
                with pytest.raises(ValueError):
                    await check_approval(selection, current, artifact, review_id)
        sidecar.write_bytes(original)
        switched = ProjectSelection(selection.path, "1" * 32)
        with pytest.raises(ProjectReadError) as stale:
            await check_approval(switched, lambda: switched, artifact, review_id)
        assert stale.value.code == "selection_changed"
        for path, error in ((artifact, "artifact_changed"), (selection.path, "project_changed")):
            data = path.read_bytes()
            path.write_bytes(data + b"\n")
            with pytest.raises(ProjectReadError) as changed:
                await check_approval(selection, current, artifact, review_id)
            assert changed.value.code == error
            path.write_bytes(data)
        assert sidecar.read_bytes() == original

        def replace_record():
            # Same reviewed content, different bytes while the files are checked.
            sidecar.write_bytes(original + b"\n")
            return selection

        with pytest.raises(ValueError, match="approval record changed"):
            await check_approval(selection, replace_record, artifact, review_id)


@pytest.mark.anyio
async def test_decline_approval_and_replay():
    with TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        selection, proposal, receipt, artifact = await fixture(folder)
        approval_path = approval_path_for(artifact)
        decisions = []

        def confirm(preview):
            assert preview["proposal"] == proposal
            assert preview["artifact"]["artifact_sha256"] == receipt["artifact_sha256"]
            assert preview["artifact"]["path"] == str(artifact)
            assert preview["artifact"]["vendor_verification"] == "not_performed"
            assert preview["approval_path"] == str(approval_path)
            content = {key: value for key, value in preview.items() if key != "review_id"}
            assert preview["review_id"] == hashlib.sha256(canonical_json(content)).hexdigest()
            decisions.append(preview)
            return len(decisions) == 2

        assert (
            await review_artifact(
                selection, lambda: selection, artifact, proposal, receipt, confirm
            )
        ) is None
        assert not approval_path.exists()
        record = await review_artifact(
            selection, lambda: selection, artifact, proposal, receipt, confirm
        )
        assert record["decision"] == "approved_documentation_copy"
        assert record["review_id"] == decisions[0]["review_id"]
        assert json.loads(approval_path.read_bytes()) == record
        original_record = approval_path.read_bytes()
        with pytest.raises(ProjectReadError) as caught:
            await review_artifact(
                selection, lambda: selection, artifact, proposal, receipt, confirm
            )
        assert caught.value.code == "destination_exists"
        assert len(decisions) == 2
        assert approval_path.read_bytes() == original_record
        assert selection.path.read_bytes() == PROJECT
        assert artifact.read_bytes() == EXPECTED


@pytest.mark.anyio
async def test_changes_after_review_and_competing_receipt(subtests):
    for event in ("source", "artifact", "selection", "collision"):
        with subtests.test(event=event), TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            selection, proposal, receipt, artifact = await fixture(folder)
            approval_path = approval_path_for(artifact)
            current = selection

            def confirm(preview):
                nonlocal current
                if event == "source":
                    selection.path.write_bytes(PROJECT + b"\n")
                elif event == "artifact":
                    artifact.write_bytes(EXPECTED + b"\n")
                elif event == "selection":
                    current = ProjectSelection(selection.path, "1" * 32)
                else:
                    approval_path.write_bytes(b"existing receipt")
                return True

            with pytest.raises(ProjectReadError) as caught:
                await review_artifact(
                    selection, lambda: current, artifact, proposal, receipt, confirm
                )
            assert (
                caught.value.code
                == (
                    {
                        "source": "project_changed",
                        "artifact": "artifact_changed",
                        "selection": "selection_changed",
                        "collision": "destination_exists",
                    }[event]
                )
            )
            if event == "collision":
                assert approval_path.read_bytes() == b"existing receipt"
            else:
                assert not approval_path.exists()
            assert selection.path.read_bytes() == (PROJECT + (b"\n" if event == "source" else b""))
            assert artifact.read_bytes() == EXPECTED + (b"\n" if event == "artifact" else b"")


@pytest.mark.anyio
async def test_invalid_receipt_rejected_before_prompt():
    with TemporaryDirectory() as directory:
        selection, proposal, receipt, artifact = await fixture(Path(directory).resolve())

        def not_called(preview):
            pytest.fail("Invalid review must fail before prompting.")

        for invalid, error in (
            ({**receipt, "path": str(artifact.with_name("Another.L5X"))}, "invalid_proposal"),
            ({**receipt, "approval_id": "0" * 64}, "invalid_proposal"),
            ({**receipt, "artifact_sha256": "0" * 64}, "artifact_changed"),
        ):
            with pytest.raises(ProjectReadError) as caught:
                await review_artifact(
                    selection, lambda: selection, artifact, proposal, invalid, not_called
                )
            assert caught.value.code == error
        assert not approval_path_for(artifact).exists()


def test_cli_confirmation_and_noninteractive_rejection():
    with TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        selection, proposal, receipt, artifact = asyncio.run(fixture(folder))
        proposal_file, receipt_file = folder / "proposal.json", folder / "creation.json"
        proposal_file.write_bytes(canonical_json(proposal))
        receipt_file.write_bytes(canonical_json(receipt))
        args = [
            "--project",
            str(selection.path),
            "--proposal",
            str(proposal_file),
            "--receipt",
            str(receipt_file),
            str(artifact),
        ]
        blocked = subprocess.run(
            [sys.executable, "-m", "logix_project_mcp.review", *args],
            input="APPROVE\n",
            text=True,
            capture_output=True,
            check=False,
        )
        assert blocked.returncode != 0
        assert "interactive terminal" in blocked.stderr
        assert not approval_path_for(artifact).exists()
        for response in ("DECLINE\n", "APPROVE\n"):
            with (
                patch.object(sys, "argv", ["review", *args]),
                patch.object(sys, "stdin", io.StringIO(response)),
                redirect_stdout(io.StringIO()) as stdout,
                redirect_stderr(io.StringIO()) as stderr,
            ):
                with patch.object(sys.stdin, "isatty", return_value=True):
                    if response.startswith("DECLINE"):
                        with pytest.raises(SystemExit) as declined:
                            main()
                        assert declined.value.code == 2
                        assert not approval_path_for(artifact).exists()
                    else:
                        main()
                        assert json.loads(stdout.getvalue()) == (
                            json.loads(approval_path_for(artifact).read_bytes())
                        )
                assert "Reviewed controller note" in stderr.getvalue()
                assert "Type APPROVE" in stderr.getvalue()
        sidecar = approval_path_for(artifact)
        original = sidecar.read_bytes()
        review_id = json.loads(original)["review_id"]
        command = [
            sys.executable,
            "-m",
            "logix_project_mcp.review",
            "--project",
            str(selection.path),
            "--check",
            review_id,
            str(artifact),
        ]
        checked = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True)
        assert checked.returncode == 0, checked.stderr
        assert json.loads(checked.stdout)["artifact"] == json.loads(original)["artifact"]
        assert sidecar.read_bytes() == original
        sidecar.write_text("invalid", encoding="utf-8")
        rejected = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True)
        assert rejected.returncode != 0
        assert not rejected.stdout
        assert "Invalid approval record" in rejected.stderr
        assert selection.path.read_bytes() == PROJECT
        assert artifact.read_bytes() == EXPECTED
