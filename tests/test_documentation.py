import asyncio
import copy
import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from jsonschema import validate
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from logix_project_mcp.documentation import (
    build_documentation_copy,
    stage_documentation_copy,
    verify_documentation_copy,
)
from logix_project_mcp.project import (
    ProjectReadError,
    ProjectSnapshot,
    controller_from_l5x,
    parse_l5x_bytes,
)
from logix_project_mcp.proposals import create_proposal
from logix_project_mcp.selection import ProjectSelection

PROJECT = b"""\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>\r
<RSLogix5000Content TargetType="Controller" SoftwareRevision="38.02">
  <!-- Keep this comment -->
  <Controller Name="Sample">
    <Description><![CDATA[Old controller description]]></Description>
    <Tags><Tag Name="Counter" DataType="DINT"><Description>Old tag text</Description><Data Format="Decorated"><DataValue Value="7"/></Data></Tag></Tags>
    <Programs><Program Name="Main">
      <Tags><Tag Name="Counter" DataType="DINT"><Description>Remove this</Description></Tag><Tag Name="Empty" DataType="BOOL" /></Tags>
      <Routines><Routine Name="MainRoutine" Type="ST"><STContent><Line Number="0"><![CDATA[// unchanged sample]]></Line></STContent></Routine></Routines>
    </Program></Programs>
  </Controller>
</RSLogix5000Content>"""

OPERATIONS = [
    {
        "operation": "set_description",
        "target": {"kind": "controller"},
        "description": "Reviewed controller note",
    },
    {
        "operation": "set_description",
        "target": {"kind": "controller_tag", "name": "Counter"},
        "description": "A & B < C > D\r\nUnicode: \u03b1",
    },
    {
        "operation": "set_description",
        "target": {"kind": "program_tag", "program": "main", "name": "counter"},
        "description": None,
    },
    {
        "operation": "set_description",
        "target": {"kind": "program_tag", "program": "Main", "name": "Empty"},
        "description": "",
    },
    {
        "operation": "set_description",
        "target": {"kind": "program", "program": "Main"},
        "description": "Program note",
    },
]

EXPECTED = (
    PROJECT.replace(b"<![CDATA[Old controller description]]>", b"Reviewed controller note")
    .replace(b"Old tag text", b"A &amp; B &lt; C &gt; D&#13;\nUnicode: \xce\xb1")
    .replace(b"<Description>Remove this</Description>", b"")
    .replace(
        b'<Tag Name="Empty" DataType="BOOL" />',
        b'<Tag Name="Empty" DataType="BOOL" ><Description></Description></Tag>',
    )
    .replace(
        b'<Program Name="Main">', b'<Program Name="Main"><Description>Program note</Description>'
    )
)


@pytest.mark.anyio
async def test_reviewed_copy_over_stdio():
    with TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        source = folder / "Sample.L5X"
        source.write_bytes(PROJECT)
        exports = folder / "Export"
        exports.mkdir()
        existing = exports / "Existing.L5X"
        existing.write_bytes(b"existing")
        server = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "logix_project_mcp.server",
                "--project",
                str(source),
                "--export-dir",
                str(exports),
            ],
        )
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            tool = tools["create_documentation_copy"]
            assert not tool.annotations.readOnlyHint
            assert not tool.annotations.destructiveHint

            async def call(name, args, error=None):
                result = await client.call_tool(name, args)
                if error:
                    assert result.isError, result
                    details = result.meta["logix-project-mcp/error"]
                    validate(details, tools[name].meta["logix-project-mcp/error-schema"])
                    assert details["code"] == error
                    return
                assert not result.isError, result.content
                validate(result.structuredContent, tools[name].outputSchema)
                return result.structuredContent

            proposal = await call(
                "preview_change_proposal",
                {
                    "operations": OPERATIONS,
                    "expected_source_sha256": hashlib.sha256(PROJECT).hexdigest(),
                },
            )
            request = {
                "proposal": proposal,
                "expected_approval_id": proposal["approval_id"],
                "filename": "Reviewed.L5X",
            }
            validate(request, tool.inputSchema)
            result = await call(tool.name, request)
            artifact = exports / request["filename"]
            assert result["path"] == str(artifact)
            assert result["approval_id"] == proposal["approval_id"]
            assert result["artifact_sha256"] == hashlib.sha256(EXPECTED).hexdigest()
            assert artifact.read_bytes() == EXPECTED
            assert source.read_bytes() == PROJECT
            verifier = tools["verify_documentation_copy"]
            assert verifier.annotations.readOnlyHint
            verification = {**request, "expected_artifact_sha256": result["artifact_sha256"]}
            validate(verification, verifier.inputSchema)
            checked = await call(verifier.name, verification)
            assert checked == (
                {
                    **result,
                    "valid": True,
                    "verification": "exact_documentation_copy",
                    "vendor_verification": "not_performed",
                }
            )
            assert (
                await asyncio.gather(
                    call(verifier.name, verification), call(verifier.name, verification)
                )
            ) == [checked, checked]
            await call(
                verifier.name,
                {**verification, "expected_artifact_sha256": "0" * 64},
                "artifact_changed",
            )
            await call(
                verifier.name, {**verification, "filename": "Missing.L5X"}, "artifact_unavailable"
            )
            await call(
                verifier.name, {**verification, "filename": "../Sample.L5X"}, "invalid_arguments"
            )
            for changed_artifact in (
                EXPECTED.replace(b"Keep this comment", b"Modified unrelated comment"),
                EXPECTED.replace(b"Reviewed controller note", b"Modified description"),
            ):
                artifact.write_bytes(changed_artifact)
                await call(verifier.name, verification, "artifact_changed")
                # Even a new digest cannot validate bytes outside the reviewed output.
                await call(
                    verifier.name,
                    {
                        **verification,
                        "expected_artifact_sha256": hashlib.sha256(changed_artifact).hexdigest(),
                    },
                    "artifact_changed",
                )
                assert artifact.read_bytes() == changed_artifact
            artifact.write_bytes(EXPECTED)
            await call(tool.name, request, "destination_exists")
            await call(tool.name, {**request, "filename": existing.name}, "destination_exists")
            await call(tool.name, {**request, "filename": "../Outside.L5X"}, "invalid_arguments")
            await call(tool.name, {**request, "filename": "Another.ACD"}, "invalid_arguments")
            modified = copy.deepcopy(proposal)
            modified["preview"][0]["after"] = "Different text"
            await call(
                tool.name,
                {**request, "filename": "Tampered.L5X", "proposal": modified},
                "invalid_proposal",
            )
            await call(verifier.name, {**verification, "proposal": modified}, "invalid_proposal")
            source.write_bytes(PROJECT + b"\n")
            await call(tool.name, {**request, "filename": "Stale.L5X"}, "project_changed")
            await call(verifier.name, verification, "project_changed")
            assert source.read_bytes() == PROJECT + b"\n"
            assert existing.read_bytes() == b"existing"
            assert set(exports.iterdir()) == {artifact, existing}


@pytest.mark.anyio
async def test_changes_during_staging_and_destination_collision():
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        source = folder / "Sample.L5X"
        source.write_bytes(PROJECT)
        selection = ProjectSelection(source)
        root = parse_l5x_bytes(PROJECT)
        proposal = create_proposal(
            selection,
            ProjectSnapshot(root, controller_from_l5x(root), hashlib.sha256(PROJECT).hexdigest()),
            OPERATIONS,
        )
        for event in ("save", "selection", "destination"):
            source.write_bytes(PROJECT)
            destination = folder / f"{event}.L5X"
            current = selection

            def stage(*args):
                nonlocal current
                artifact = build_documentation_copy(*args)
                if event == "save":
                    source.write_bytes(PROJECT + b"\n")
                elif event == "selection":
                    current = ProjectSelection(source, "0" * 32)
                else:
                    destination.write_bytes(b"competing file")
                return artifact

            with patch(
                "logix_project_mcp.documentation.build_documentation_copy", side_effect=stage
            ):
                with pytest.raises(ProjectReadError) as caught:
                    await stage_documentation_copy(
                        selection,
                        lambda: current,
                        folder,
                        destination.name,
                        proposal,
                        proposal["approval_id"],
                    )
            assert (
                caught.value.code
                == (
                    {
                        "save": "project_changed",
                        "selection": "selection_changed",
                        "destination": "destination_exists",
                    }[event]
                )
            )
            if event == "destination":
                assert destination.read_bytes() == b"competing file"
            else:
                assert not destination.exists()
            assert source.read_bytes() == PROJECT + (b"\n" if event == "save" else b"")
        assert set(folder.iterdir()) == {source, folder / "destination.L5X"}


@pytest.mark.anyio
async def test_verification_detects_changes_during_read(subtests):
    with TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        source = folder / "Sample.L5X"
        artifact = folder / "Approved.L5X"
        selection = ProjectSelection(source)
        root = parse_l5x_bytes(PROJECT)
        proposal = create_proposal(
            selection,
            ProjectSnapshot(root, controller_from_l5x(root), hashlib.sha256(PROJECT).hexdigest()),
            OPERATIONS,
        )
        for event in ("source", "artifact", "selection"):
            with subtests.test(event=event):
                source.write_bytes(PROJECT)
                artifact.write_bytes(EXPECTED)
                current = selection

                def change_during_verification(*args):
                    nonlocal current
                    expected = build_documentation_copy(*args)
                    if event == "source":
                        source.write_bytes(PROJECT + b"\n")
                    elif event == "artifact":
                        artifact.write_bytes(EXPECTED + b"\n")
                    else:
                        current = ProjectSelection(source, "0" * 32)
                    return expected

                with patch(
                    "logix_project_mcp.documentation.build_documentation_copy",
                    side_effect=change_during_verification,
                ):
                    with pytest.raises(ProjectReadError) as caught:
                        await verify_documentation_copy(
                            selection,
                            lambda: current,
                            folder,
                            artifact.name,
                            proposal,
                            proposal["approval_id"],
                            hashlib.sha256(EXPECTED).hexdigest(),
                        )
                assert (
                    caught.value.code
                    == (
                        {
                            "source": "project_changed",
                            "artifact": "artifact_changed",
                            "selection": "selection_changed",
                        }[event]
                    )
                )
                assert source.read_bytes() == PROJECT + (b"\n" if event == "source" else b"")
                assert artifact.read_bytes() == (EXPECTED + (b"\n" if event == "artifact" else b""))
                assert set(folder.iterdir()) == {source, artifact}


def test_unsupported_encoding_is_not_modified():
    data = (
        PROJECT.decode("utf-8-sig")
        .replace('encoding="UTF-8"', 'encoding="UTF-16"')
        .encode("utf-16")
    )
    root = parse_l5x_bytes(data)
    selection = ProjectSelection(Path("Sample.L5X"))
    proposal = create_proposal(
        selection,
        ProjectSnapshot(root, controller_from_l5x(root), hashlib.sha256(data).hexdigest()),
        OPERATIONS,
    )
    with pytest.raises(ProjectReadError) as caught:
        build_documentation_copy(data, selection, proposal, proposal["approval_id"])
    assert caught.value.code == "invalid_proposal"
