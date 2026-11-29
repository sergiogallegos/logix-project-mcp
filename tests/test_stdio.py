import asyncio
import hashlib
import json
import os
import sys
import sysconfig
from datetime import timedelta
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from jsonschema import validate
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT = b"""<RSLogix5000Content SoftwareRevision="38.00" TargetType="Controller">
  <Controller Name="Sample" ProcessorType="1756-L85E">
    <Tags><Tag Name="ControllerTag" DataType="DINT" /></Tags>
    <Programs><Program Name="MainProgram">
      <Tags><Tag Name="ProgramTag" DataType="BOOL" /></Tags>
      <Routines><Routine Name="MainRoutine" Type="RLL">
        <RLLContent><Rung Number="0"><Comment>Sample rung</Comment></Rung></RLLContent>
      </Routine></Routines>
    </Program></Programs>
  </Controller>
</RSLogix5000Content>"""
NATIVE_TEST_PROJECT = os.environ.get("LOGIX_PROJECT_MCP_TEST_PROJECT")


@pytest.mark.anyio
class TestStdio:
    def assert_tool_error(self, result, code, error_schema):
        assert result.isError
        assert result.structuredContent is None
        details = result.meta["logix-project-mcp/error"]
        validate(details, error_schema)
        assert set(details) == {"code", "message"}
        assert details["code"] == code
        assert result.content[0].text == details["message"]

    async def test_export_creates_only_new_files_in_selected_directory(self, subtests):
        with TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            project = home / "Sample.L5X"
            project.write_bytes(PROJECT)
            exports = home / "Reviewed exports"
            exports.mkdir()
            existing = exports / "Existing.L5X"
            existing.write_bytes(b"existing")
            unrelated = exports / "notes.txt"
            unrelated.write_bytes(b"notes")
            server = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "logix_project_mcp.server",
                    "--project",
                    str(project),
                    "--export-dir",
                    str(exports),
                ],
            )

            async with (
                stdio_client(server) as (reader, writer),
                ClientSession(reader, writer) as client,
            ):
                await client.initialize()
                tool = next(
                    tool
                    for tool in (await client.list_tools()).tools
                    if tool.name == "export_project"
                )
                assert not tool.annotations.readOnlyHint
                assert not tool.annotations.destructiveHint
                caps = await client.call_tool("get_capabilities")
                assert not caps.structuredContent["read_only"]
                error_schema = tool.meta["logix-project-mcp/error-schema"]

                request = {"filename": "Project copy.L5X"}
                validate(request, tool.inputSchema)
                result = await client.call_tool(tool.name, request)
                assert not result.isError, result.content
                validate(result.structuredContent, tool.outputSchema)
                output = exports / request["filename"]
                assert result.structuredContent == (
                    {
                        "path": str(output),
                        "format": "l5x",
                        "component": None,
                        "source_sha256": hashlib.sha256(PROJECT).hexdigest(),
                    }
                )
                assert output.read_bytes() == PROJECT

                for filename in (
                    "../Elsewhere.L5X",
                    r"C:\Elsewhere.L5X",
                    "file:stream.L5X",
                    "NUL.L5X",
                    "project.ACD",
                ):
                    with subtests.test(filename=filename):
                        error = await client.call_tool(tool.name, {"filename": filename})
                        self.assert_tool_error(error, "invalid_arguments", error_schema)
                routine = {"kind": "routine", "program": "MainProgram", "name": "MainRoutine"}
                error = await client.call_tool(
                    tool.name, {"filename": "Wrong.L5K", "component": routine}
                )
                self.assert_tool_error(error, "invalid_arguments", error_schema)
                error = await client.call_tool(
                    tool.name,
                    {
                        "filename": "Wrong.L5X",
                        "component": {
                            "kind": "rungs",
                            "program": "MainProgram",
                            "routine": "MainRoutine",
                            "first": 2,
                            "last": 1,
                        },
                    },
                )
                self.assert_tool_error(error, "invalid_arguments", error_schema)
                for filename in (existing.name, output.name):
                    error = await client.call_tool(tool.name, {"filename": filename})
                    self.assert_tool_error(error, "destination_exists", error_schema)

                assert project.read_bytes() == PROJECT
                invalid = (
                    b'<RSLogix5000Content TargetType="Routine"><Controller /></RSLogix5000Content>'
                )
                project.write_bytes(invalid)
                error = await client.call_tool(tool.name, {"filename": "Invalid.L5X"})
                self.assert_tool_error(error, "invalid_project", error_schema)
                assert project.read_bytes() == invalid
            assert existing.read_bytes() == b"existing"
            assert unrelated.read_bytes() == b"notes"
            assert output.read_bytes() == PROJECT
            assert set(exports.iterdir()) == {existing, unrelated, output}
            assert not (home / "Elsewhere.L5X").exists()

    async def test_linked_files_and_retry_in_one_session(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            project = home / "Selected.L5X"
            project.write_bytes(PROJECT)
            saved = home / "Saved.L5X"
            saved.write_bytes(PROJECT)
            exports = home / "Exports"
            exports.mkdir()
            destination = exports / "Copy.L5X"
            try:
                destination.symlink_to(saved)
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314:
                    pytest.skip("Windows account cannot create symbolic links")
                raise
            server = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "logix_project_mcp.server",
                    "--project",
                    str(project),
                    "--export-dir",
                    str(exports),
                ],
            )
            async with stdio_client(server) as streams, ClientSession(*streams) as client:
                await client.initialize()
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                schema = tools["get_project"].meta["logix-project-mcp/error-schema"]
                assert not (await client.call_tool("get_project")).isError
                project.unlink()
                project.symlink_to(saved)
                self.assert_tool_error(
                    await client.call_tool("get_project"), "project_unavailable", schema
                )
                project.unlink()
                project.write_bytes(PROJECT)
                args = {"filename": destination.name}
                self.assert_tool_error(
                    await client.call_tool("export_project", args), "destination_exists", schema
                )
                assert destination.is_symlink()
                destination.unlink()
                result = await client.call_tool("export_project", args)
                assert not result.isError, result.content
                assert destination.read_bytes() == PROJECT
                assert saved.read_bytes() == PROJECT

    async def test_inspect_selected_project_without_modifying_it(self, subtests):
        with TemporaryDirectory() as directory:
            project = Path(directory) / "Sample.L5X"
            project.write_bytes(PROJECT)
            launcher = Path(sysconfig.get_path("scripts")) / (
                "logix-project-mcp.exe" if os.name == "nt" else "logix-project-mcp"
            )
            server = StdioServerParameters(command=str(launcher), args=["--project", str(project)])

            async with (
                stdio_client(server) as (reader, writer),
                ClientSession(reader, writer) as client,
            ):
                initialized = await client.initialize()
                assert initialized.protocolVersion == "2025-11-25"
                assert initialized.capabilities.tools is not None
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                assert set(tools) == (
                    {
                        "get_capabilities",
                        "get_inventory",
                        "get_project",
                        "list_tags",
                        "read_routine",
                        "search_project",
                        "find_references",
                        "preview_change_proposal",
                        "validate_change_proposal",
                        "preview_tag_edit",
                        "preview_routine_edit",
                    }
                )
                error_schema = tools["get_project"].meta["logix-project-mcp/error-schema"]
                for tool in tools.values():
                    assert tool.annotations.readOnlyHint
                    assert tool.meta["logix-project-mcp/error-schema"] == error_schema
                    assert not tool.inputSchema["additionalProperties"]
                for name in (
                    "get_inventory",
                    "get_project",
                    "list_tags",
                    "read_routine",
                    "search_project",
                    "find_references",
                ):
                    assert "source_sha256" in tools[name].outputSchema["required"]
                assert tools["get_project"].inputSchema["properties"] == {}
                assert tools["get_capabilities"].inputSchema["properties"] == {}
                assert set(tools["list_tags"].inputSchema["properties"]) == {"program"}
                assert not tools["list_tags"].inputSchema.get("required")
                assert set(tools["read_routine"].inputSchema["required"]) == (
                    {"program", "routine"}
                )
                schemas = {name: tool.outputSchema["properties"] for name, tool in tools.items()}
                assert schemas["list_tags"]["result"]["type"] == "array"
                assert schemas["read_routine"]["result"]["type"] == "string"

                capabilities = await client.call_tool("get_capabilities")
                assert not capabilities.isError, capabilities.content
                assert capabilities.structuredContent == (
                    {
                        "schema_version": 1,
                        "project": {"file": "Sample.L5X", "format": "l5x"},
                        "formats": [
                            {
                                "format": name,
                                "requires_windows": native,
                                "requires_rockwell_sdk": native,
                            }
                            for name, native in [("acd", True), ("l5k", True), ("l5x", False)]
                        ],
                        "read_only": True,
                        "platform": sys.platform,
                        "rockwell_sdk_module_found": find_spec("logix_designer_sdk") is not None,
                    }
                )

                summary, tags, controller_tags, routine = await asyncio.gather(
                    client.call_tool("get_project"),
                    client.call_tool("list_tags", {"program": "mainprogram"}),
                    client.call_tool("list_tags", {"program": None}),
                    client.call_tool(
                        "read_routine", {"program": "MainProgram", "routine": "MainRoutine"}
                    ),
                )
                for read in (summary, tags, controller_tags, routine):
                    assert not read.isError, read.content
                    assert read.structuredContent["source_sha256"] == (
                        hashlib.sha256(PROJECT).hexdigest()
                    )
                assert summary.structuredContent["controller"] == "Sample"
                assert summary.structuredContent["file"] == "Sample.L5X"
                assert summary.structuredContent["format"] == "l5x"
                assert summary.structuredContent["software_revision"] == "38.00"
                assert summary.structuredContent["programs"][0]["name"] == "MainProgram"
                assert tags.structuredContent["result"][0]["name"] == "ProgramTag"
                assert controller_tags.structuredContent["result"][0]["name"] == "ControllerTag"
                assert json.loads(tags.content[0].text) == tags.structuredContent["result"][0]
                assert "Sample rung" in routine.structuredContent["result"]
                assert routine.content[0].text == routine.structuredContent["result"]
                assert project.read_bytes() == PROJECT

                missing = await client.call_tool("list_tags", {"program": "Missing"})
                self.assert_tool_error(missing, "not_found", error_schema)
                missing_routine = await client.call_tool(
                    "read_routine", {"program": "MainProgram", "routine": "Missing"}
                )
                self.assert_tool_error(missing_routine, "not_found", error_schema)
                for name, arguments in (
                    ("read_routine", {"program": "MainProgram"}),
                    ("list_tags", {"program": 4}),
                    ("get_project", {"path": "Other.L5X"}),
                ):
                    with subtests.test(tool=name, arguments=arguments):
                        invalid = await client.call_tool(name, arguments)
                        self.assert_tool_error(invalid, "invalid_arguments", error_schema)
                unknown = await client.call_tool("missing_tool")
                self.assert_tool_error(unknown, "unknown_tool", error_schema)

                project.unlink()
                other = project.with_name("Other.L5X")
                other.write_bytes(PROJECT.replace(b'Name="Sample"', b'Name="Other"'))
                unavailable = await client.call_tool("get_project")
                self.assert_tool_error(unavailable, "project_unavailable", error_schema)
                assert "Could not read Sample.L5X" in unavailable.content[0].text
                capabilities_after_removal = await client.call_tool("get_capabilities")
                assert not capabilities_after_removal.isError, capabilities_after_removal.content
                assert capabilities_after_removal.structuredContent == (
                    capabilities.structuredContent
                )

                for data, message in (
                    (b"<RSLogix5000Content>", "line 1"),
                    (b"<!DOCTYPE PrivateSample>" + PROJECT, "prohibited XML declaration"),
                    (
                        b'<?xml version="1.0" encoding="PrivateSample"?>' + PROJECT,
                        "unsupported encoding",
                    ),
                ):
                    with subtests.test(message=message):
                        project.write_bytes(data)
                        malformed = await client.call_tool("get_project")
                        self.assert_tool_error(malformed, "invalid_project", error_schema)
                        assert message in malformed.content[0].text
                        assert "PrivateSample" not in malformed.content[0].text

                if sys.platform == "win32":
                    import msvcrt

                    project.write_bytes(PROJECT)
                    with project.open("r+b") as locked:
                        msvcrt.locking(locked.fileno(), msvcrt.LK_NBLCK, 1)
                        unavailable = await client.call_tool("get_project")
                        self.assert_tool_error(unavailable, "project_unavailable", error_schema)
                        assert str(project.parent) not in unavailable.content[0].text

                saved = PROJECT.replace(b'Name="Sample"', b'Name="Updated"')
                project.write_bytes(saved)
                refreshed = await client.call_tool("get_project")
                assert not refreshed.isError, refreshed.content
                assert refreshed.structuredContent["controller"] == "Updated"
                assert refreshed.structuredContent["source_sha256"] == (
                    hashlib.sha256(saved).hexdigest()
                )
                assert project.read_bytes() == saved

    @pytest.mark.skipif(
        not (sys.platform == "win32" and NATIVE_TEST_PROJECT), reason="Windows SDK sample required"
    )
    async def test_inspect_native_project_without_modifying_it(self):
        project = Path(NATIVE_TEST_PROJECT).resolve(strict=True)
        assert project.suffix.lower() in {".acd", ".l5k"}
        with project.open("rb") as source:
            original = hashlib.file_digest(source, "sha256").digest()

        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "logix_project_mcp.server", "--project", str(project)],
            env=dict(os.environ),
        )

        try:
            async with (
                stdio_client(server) as (reader, writer),
                ClientSession(
                    reader, writer, read_timeout_seconds=timedelta(seconds=100)
                ) as client,
            ):
                await client.initialize()
                assert (await client.list_tools()).tools
                capabilities = await client.call_tool("get_capabilities")
                assert not capabilities.isError, capabilities.content
                assert capabilities.structuredContent["project"] == (
                    {
                        "file": project.name,
                        "format": project.suffix[1:].lower(),
                    }
                )
                assert capabilities.structuredContent["rockwell_sdk_module_found"]
                for _ in range(2):
                    summary = await client.call_tool("get_project")
                    assert not summary.isError, summary.content
                    assert summary.structuredContent["controller"]
                    assert summary.structuredContent["software_revision"]
                    assert summary.structuredContent["format"] == project.suffix[1:].lower()
                    assert summary.structuredContent["source_sha256"] == original.hex()
                preview = await client.call_tool(
                    "preview_change_proposal",
                    {
                        "expected_source_sha256": original.hex(),
                        "operations": [
                            {
                                "operation": "set_description",
                                "target": {"kind": "controller"},
                                "description": "Synthetic review note",
                            }
                        ],
                    },
                )
                assert not preview.isError, preview.content
                proposal = preview.structuredContent
                assert proposal["source"]["source_sha256"] == original.hex()
                assert proposal["preview"][0]["after"] == "Synthetic review note"
                verified = await client.call_tool(
                    "validate_change_proposal",
                    {
                        "proposal": proposal,
                        "expected_approval_id": proposal["approval_id"],
                    },
                )
                assert not verified.isError, verified.content
                assert verified.structuredContent["valid"]
        finally:
            with project.open("rb") as source:
                assert hashlib.file_digest(source, "sha256").digest() == original
