import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from logix_project_mcp import native_review as native
from logix_project_mcp import project as reader
from logix_project_mcp.project import (
    ProjectReadError,
    ProjectSnapshot,
    parse_l5x,
    parse_l5x_bytes,
    read_project,
)
from logix_project_mcp.proposals import create_proposal
from logix_project_mcp.selection import ProjectSelection

TARGET = {"kind": "routine", "program": "MainProgram", "name": "InspectText"}
NOTE = "Reviewed <text> & ]]> ✓"
OPERATIONS = [{"operation": "set_description", "target": TARGET, "description": NOTE}]
FULL = (
    b'<RSLogix5000Content TargetType="Controller" SoftwareRevision="38.02"><Controller Name="Sample">'
    b'<Programs><Program Name="MainProgram"><Routines><Routine Name="InspectText" Type="ST">'
    b'<STContent><Line Number="0">count := 0;</Line></STContent></Routine></Routines></Program>'
    b"</Programs></Controller></RSLogix5000Content>"
)
COMPONENT = FULL.replace(
    b'TargetType="Controller"', b'TargetType="Routine" TargetName="InspectText"'
).replace(b"<Routine Name=", b'<Routine Use="Target" Name=')


@pytest.mark.anyio
class TestNativeReview:
    @pytest.fixture(autouse=True)
    def setup_project(self, tmp_path, patch_stack):
        self.folder = tmp_path.resolve()
        self.source = self.folder / "Source.ACD"
        self.source.write_bytes(FULL)
        self.destination = self.folder / "Export"
        self.selection = ProjectSelection(self.source)
        root = parse_l5x(self.source)
        snap = ProjectSnapshot(root, root.find("Controller"), native.sha256_file(self.source))
        self.proposal = create_proposal(self.selection, snap, OPERATIONS)
        patch_stack.enter_context(patch.object(native, "sys", Mock(platform="win32")))
        patch_stack.enter_context(patch.object(native, "export_snapshot", self.export))
        self.importer = patch_stack.enter_context(
            patch.object(native, "run_sdk_worker", side_effect=self.import_xml)
        )
        self.build = patch_stack.enter_context(
            patch.object(native, "check_build", side_effect=self.build_report)
        )

    async def build_report(self, acd, digest, *, known_revision):
        return {
            "status": "passed",
            "artifact_sha256": digest,
            "software_revision": known_revision,
            "diagnostics": [],
        }

    async def export(self, acd, output, name, xpath=None):
        output.write_bytes(COMPONENT if xpath else acd.read_bytes())

    async def import_xml(self, name, action, mode, acd, component, xpath):
        assert (action, mode, xpath) == (
            "import",
            "--import-routine",
            "Controller/Programs/Program[@Name='MainProgram']/Routines",
        )
        assert Path(acd) != self.source
        data = Path(component).read_bytes()
        start, end = (
            data.index(b"<Description>"),
            data.index(b"</Description>") + len(b"</Description>"),
        )
        Path(acd).write_bytes(FULL.replace(b"<STContent>", data[start:end] + b"<STContent>"))

    async def publish(self, confirm=lambda _: True, current=None):
        return await native.publish_native(
            current or (lambda: self.selection),
            self.proposal,
            self.proposal["approval_id"],
            self.destination,
            confirm,
        )

    async def test_concurrent_reviews_publish_one_complete_pair(self):
        results = await asyncio.gather(self.publish(), self.publish(), return_exceptions=True)
        (result,) = [value for value in results if isinstance(value, dict)]
        assert [e.code for e in results if isinstance(e, ProjectReadError)] == (
            ["destination_exists"]
        )
        assert {p.name for p in self.destination.iterdir()} == (
            {"Reviewed.ACD", "Routine.L5X", "Reviewed.ACD.approval.json"}
        )
        record = Path(result["approval_path"])
        assert native.sha256_file(record) == result["review_id"]
        assert json.loads(record.read_bytes()) == (
            {k: v for k, v in result.items() if k != "review_id"}
        )
        for fmt, name in result["outputs"].items():
            path = Path(name)
            assert native.sha256_file(path) == result["sha256"][fmt]
            assert parse_l5x(path).findtext(".//Routine/Description") == NOTE
        with pytest.raises(ProjectReadError, match="new output directory"):
            await self.publish()
        assert result["sha256"] == (
            {k: native.sha256_file(Path(v)) for k, v in result["outputs"].items()}
        )
        assert self.source.read_bytes() == FULL
        assert result["build"]["status"] == "passed"

    async def test_build_error_prevents_native_publication(self):
        self.build.side_effect = None
        self.build.return_value = {
            "status": "failed",
            "diagnostics": ["Synthetic compiler diagnostic"],
        }
        with pytest.raises(ProjectReadError, match="Verify Controller") as error:
            await self.publish()
        assert error.value.code == "export_failed"
        assert "Synthetic compiler diagnostic" not in str(error.value)
        assert list(self.folder.iterdir()) == [self.source]
        assert self.source.read_bytes() == FULL

    async def test_check_rejects_replay_tampering_and_changed_selection(self):
        receipt = await self.publish()

        async def check(current=lambda: self.selection):
            return await native.check_native_approval(
                current, self.destination, receipt["review_id"]
            )

        assert await check() == receipt
        for path, error in (
            (self.source, "source has changed"),
            (Path(receipt["outputs"]["acd"]), "approved output"),
            (Path(receipt["outputs"]["l5x"]), "approved output"),
            (Path(receipt["approval_path"]), "retained review ID"),
        ):
            data = path.read_bytes()
            path.write_bytes(data + b" ")
            with pytest.raises(ProjectReadError, match=error):
                await check()
            path.write_bytes(data)
        refreshed = self.selection._replace(selection_id="a" * 32)
        with pytest.raises(ProjectReadError, match="different saved project selection"):
            await check(lambda: refreshed)
        with pytest.raises(ProjectReadError, match="selection changed"):
            await check(Mock(side_effect=[self.selection, refreshed]))
        relocated = self.folder / "Relocated"
        self.destination.rename(relocated)
        with pytest.raises(ProjectReadError, match="different output directory"):
            await native.check_native_approval(
                lambda: self.selection, relocated, receipt["review_id"]
            )
        assert not self.destination.exists()

    async def test_read_only_check_from_noninteractive_cli(self):
        receipt = await self.publish()
        args = [
            sys.executable,
            "-m",
            "logix_project_mcp.native_review",
            "--project",
            str(self.source),
            "--check",
            receipt["review_id"],
            str(self.destination),
        ]

        def invoke(command):
            return subprocess.run(command, input="", capture_output=True, text=True, timeout=30)

        verified = await asyncio.to_thread(invoke, args)
        assert verified.returncode == 0, verified.stderr
        assert json.loads(verified.stdout) == receipt
        component = Path(receipt["outputs"]["l5x"])
        saved_component = component.read_bytes()
        component.unlink()
        missing = await asyncio.to_thread(invoke, args)
        assert missing.returncode == 1
        assert missing.stdout == ""
        assert "Check the paths" in missing.stderr
        assert str(self.folder) not in missing.stderr
        component.write_bytes(saved_component)
        assert (await asyncio.to_thread(invoke, args)).returncode == 0
        args[-2] = self.proposal["approval_id"]
        rejected = await asyncio.to_thread(invoke, args)
        assert rejected.returncode == 1
        assert "retained review ID" in rejected.stderr
        authorize = args[:5] + [
            "--proposal",
            "unused.json",
            "--approval-id",
            self.proposal["approval_id"],
            str(self.folder / "Second"),
        ]
        declined = await asyncio.to_thread(invoke, authorize)
        assert declined.returncode == 2
        assert "interactive terminal" in declined.stderr
        assert not (self.folder / "Second").exists()

    async def test_manual_result_is_retained_and_mid_check_save_is_rejected(self):
        async def manual(acd, digest, *, known_revision):
            return {
                "status": "manual_required",
                "artifact_sha256": digest,
                "software_revision": known_revision,
                "diagnostics": ["Verify Controller in Studio."],
            }

        self.build.side_effect = manual
        receipt = await self.publish()
        checked = await native.check_native_approval(
            lambda: self.selection, self.destination, receipt["review_id"]
        )
        assert checked["build"] == receipt["build"]
        snapshot = native.snapshot_artifact

        async def save(path, snapshot_path):
            digest = await snapshot(path, snapshot_path)
            if path.name == "Routine.L5X":
                self.source.write_bytes(FULL + b" ")
            return digest

        with patch.object(native, "snapshot_artifact", side_effect=save):
            with pytest.raises(ProjectReadError, match="changed while checking"):
                await native.check_native_approval(
                    lambda: self.selection, self.destination, receipt["review_id"]
                )

    @pytest.mark.parametrize("filename", ["Routine.L5X", "unexpected.log"])
    async def test_bundle_changed_during_build_prevents_publication(self, filename):
        async def alter_component(acd, digest, *, known_revision):
            acd.with_name(filename).write_bytes(b"altered")
            return {"status": "passed"}

        self.build.side_effect = alter_component
        with pytest.raises(ProjectReadError, match="changed before publication"):
            await self.publish()
        assert list(self.folder.iterdir()) == [self.source]

    def test_readback_preserves_unrelated_aoi_and_opaque_content(self):
        aoi = (
            b'<AddOnInstructionDefinitions><AddOnInstructionDefinition Name="Example" Revision="1.0"/>'
            b'<EncodedData EncodedType="AddOnInstructionDefinition"> <Blob>opaque data</Blob></EncodedData>'
            b"</AddOnInstructionDefinitions>"
        )
        source = FULL.replace(b"<Programs>", aoi + b"<Programs>")
        reviewed = source.replace(b"<STContent>", b"<Description>Approved</Description><STContent>")
        proposal = {"preview": [{"after": "Approved"}]}
        native.verify_readback(parse_l5x_bytes(source), parse_l5x_bytes(reviewed), TARGET, proposal)
        for changed in (
            reviewed.replace(b'1.0"', b'2.0"'),
            reviewed.replace(b"opaque data", b"modified data"),
            reviewed.replace(b" <Blob>", b"  <Blob>"),
        ):
            with pytest.raises(ProjectReadError, match="outside the reviewed description"):
                native.verify_readback(
                    parse_l5x_bytes(source), parse_l5x_bytes(changed), TARGET, proposal
                )
        signed = reviewed.replace(
            b"</RSLogix5000Content>", b"<SafetySignature/></RSLogix5000Content>"
        )
        with pytest.raises(ProjectReadError) as rejected:
            native.verify_readback(
                parse_l5x_bytes(source), parse_l5x_bytes(signed), TARGET, proposal
            )
        assert rejected.value.code == "unsupported_safety_content"

    async def test_failed_or_cancelled_import_never_publishes(self):
        assert await self.publish(lambda _: False) is None
        self.importer.assert_not_awaited()

        async def interrupt_import(name, action, mode, acd, component, xpath):
            Path(acd).write_bytes(b"incomplete import")
            raise failure

        self.importer.side_effect = interrupt_import
        for failure in (ProjectReadError("sdk_error", "import failed"), asyncio.CancelledError()):
            with pytest.raises(type(failure)):
                await self.publish()
            assert list(self.folder.iterdir()) == [self.source]
            assert self.source.read_bytes() == FULL
        self.importer.side_effect = self.import_xml
        receipt = await self.publish()
        assert (
            await native.check_native_approval(
                lambda: self.selection, self.destination, receipt["review_id"]
            )
            == receipt
        )

    async def test_new_save_and_selection_switch_during_review(self):
        def save(_):
            self.source.write_bytes(FULL + b" ")
            return True

        with pytest.raises(ProjectReadError, match="changed during"):
            await self.publish(save)
        self.importer.assert_not_awaited()
        with pytest.raises(ProjectReadError, match="changed after preview"):
            await self.publish()
        assert self.source.read_bytes() == FULL + b" "
        self.source.write_bytes(FULL)
        changed = ProjectSelection(self.source, "a" * 32)
        with pytest.raises(ProjectReadError, match="selection changed"):
            await self.publish(current=Mock(side_effect=[self.selection, changed]))
        assert list(self.folder.iterdir()) == [self.source]

    async def test_source_saved_during_import_and_late_destination_collision(self):
        async def late_save(*args):
            await self.import_xml(*args)
            self.source.write_bytes(FULL + b" ")

        self.importer.side_effect = late_save
        with pytest.raises(ProjectReadError, match="source changed"):
            await self.publish()
        assert not self.destination.exists()
        assert self.source.read_bytes() == FULL + b" "
        self.source.write_bytes(FULL)

        async def late_collision(*args):
            await self.import_xml(*args)
            self.destination.mkdir()
            (self.destination / "Reviewed.ACD").write_bytes(b"prior output")

        self.importer.side_effect = late_collision
        with pytest.raises(ProjectReadError, match="occupied"):
            await self.publish()
        assert (self.destination / "Reviewed.ACD").read_bytes() == b"prior output"
        assert not (self.destination / "Routine.L5X").exists()

    async def test_verification_rejects_wrong_revision_logic_text_and_identity(self):
        async def wrong_import(*args):
            await self.import_xml(*args)
            path = Path(args[3])
            path.write_bytes(path.read_bytes().replace(original, replacement))

        self.importer.side_effect = wrong_import
        for original, replacement in (
            (b"38.02", b"38.01"),
            (b"count := 0", b"count := 1"),
            (b"Reviewed", b"Other"),
        ):
            with pytest.raises(ProjectReadError):
                await self.publish()
            assert not self.destination.exists()
        self.proposal["approval_id"] = "0" * 64
        with pytest.raises(ProjectReadError, match="approval identity"):
            await self.publish()
        assert self.source.read_bytes() == FULL


@pytest.mark.skipif(
    not (sys.platform == "win32" and os.getenv("LOGIX_PROJECT_MCP_TEST_NATIVE_OUTPUT_ACD")),
    reason="Synthetic Windows SDK routine documentation sample required",
)
@pytest.mark.anyio
async def test_reopened_native_and_component(tmp_path):
    source = Path(os.environ["LOGIX_PROJECT_MCP_TEST_NATIVE_OUTPUT_ACD"]).resolve()
    selection = ProjectSelection(source)
    fingerprint = native.sha256_file(source)
    snapshot = await read_project(source)
    proposal = create_proposal(
        selection, snapshot, [{**OPERATIONS[0], "description": "Native review sample"}]
    )
    output = tmp_path / "Approved"

    async def publish():
        return await native.publish_native(
            lambda: selection, proposal, proposal["approval_id"], output, lambda _: True
        )

    async def interrupt_import(name, action, *args):
        assert action == "import"
        # Launch the normal child, then expire only this import's deadline.
        with patch.object(reader, "SDK_TIMEOUT_SECONDS", 0):
            await reader.run_sdk_worker(name, action, *args)

    with patch.object(native, "run_sdk_worker", interrupt_import):
        with pytest.raises(ProjectReadError) as error:
            await publish()
    assert error.value.code == "sdk_timeout"
    assert not list(tmp_path.iterdir())
    assert native.sha256_file(source) == fingerprint

    receipt = await publish()
    assert receipt["build"]["status"] == "passed"
    assert receipt["build"]["artifact_sha256"] == receipt["sha256"]["acd"]
    assert (
        await native.check_native_approval(lambda: selection, output, receipt["review_id"])
        == receipt
    )
    for kind, filename in receipt["outputs"].items():
        assert native.sha256_file(Path(filename)) == receipt["sha256"][kind]
    assert (
        parse_l5x(output / "Routine.L5X").findtext(".//Routine[@Use='Target']/Description")
    ) == "Native review sample"
    assert native.sha256_file(source) == fingerprint
