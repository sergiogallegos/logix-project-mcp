import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, fromstring, indent, tostring

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASELINE = b"""<RSLogix5000Content TargetType="Controller" SoftwareRevision="38.02" Owner="First" ExportDate="Monday">
  <Controller Name="Fixture" ProcessorType="1756-L85E" MajorRev="38" TimeSlice="20" ProjectCreationDate="First save">
    <RedundancyInfo Enabled="false" />
    <Tags><Tag Name="Shared" DataType="DINT" />
      <Tag Name="OldTag" DataType="DINT" />
      <Tag Name="Value" DataType="DINT"><Data Format="L5K">7</Data>
        <Data Format="Decorated"><DataValue DataType="DINT" Value="7" /></Data>
      </Tag>
    </Tags>
    <Programs><Program Name="Main" MainRoutineName="Ladder">
      <Tags><Tag Name="Shared" DataType="BOOL" /></Tags>
      <Routines>
        <Routine Name="Ladder" Type="RLL"><RLLContent><Rung Number="0" Type="N">
          <Comment>Review this rung</Comment><Text>XIC(Shared)OTE(Ready);</Text>
        </Rung></RLLContent></Routine>
        <Routine Name="Code" Type="ST"><STContent><Line Number="0">  Value := 7;  </Line></STContent></Routine>
        <EncodedData Name="Locked" Type="ST" EncodedType="Routine">BASELINE_SECRET</EncodedData>
      </Routines>
    </Program><Program Name="Spare" /></Programs>
    <Tasks><Task Name="MainTask" Type="CONTINUOUS"><ScheduledPrograms>
      <ScheduledProgram Name="Main" /><ScheduledProgram Name="Spare" />
    </ScheduledPrograms></Task></Tasks>
  </Controller>
</RSLogix5000Content>"""


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def round_trip() -> Element:
    root = fromstring(BASELINE)
    root.set("Owner", "Second")
    root.set("ExportDate", "Tuesday")
    controller = root.find("Controller")
    controller.set("ProjectCreationDate", "Second save")
    controller.set("LastModifiedDate", "Tuesday noon")
    controller.set("LastModifiedBy", "Second operator")
    controller.set("Use", "Target")
    tag = controller.find('Tags/Tag[@Name="Value"]')
    tag.remove(tag.find('Data[@Format="L5K"]'))
    tag.attrib = dict(reversed(list(tag.attrib.items())))
    controller.find("Programs/Program/Routines/EncodedData").text = "AFTER_SECRET"
    controller.find("Programs/Program/Routines/Routine").set("EditedDate", "Tuesday")
    indent(root, space="     ")
    return root


def changed() -> bytes:
    root = round_trip()
    controller = root.find("Controller")
    controller.set("TimeSlice", "30")
    controller.set("ProjectSN", "16#0000_0002")
    controller.find("RedundancyInfo").set("Enabled", "true")
    tags = controller.find("Tags")
    tags.remove(tags.find('Tag[@Name="OldTag"]'))
    tags.find('Tag[@Name="Value"]/Data/DataValue').set("Value", "8")
    main = controller.find('Programs/Program[@Name="Main"]')
    main.find('Tags/Tag[@Name="Shared"]').set("DataType", "DINT")
    SubElement(main.find("Tags"), "Tag", Name="NewTag", DataType="BOOL")
    main.find(
        'Routines/Routine[@Name="Ladder"]/RLLContent/Rung/Text'
    ).text = "XIO(Shared)OTE(Ready);"
    main.find('Routines/Routine[@Name="Code"]/STContent/Line').text = "  Value := 8;  "
    schedule = controller.find("Tasks/Task/ScheduledPrograms")
    schedule[:] = reversed(list(schedule))
    SubElement(controller.find("Programs"), "Program", Name="NewProgram")
    return tostring(root)


@pytest.mark.anyio
async def test_same_named_snapshots_and_scoped_review_over_stdio():
    with TemporaryDirectory() as directory:
        before = Path(directory) / "before" / "Fixture.L5X"
        after = Path(directory) / "after" / "Fixture.L5X"
        before.parent.mkdir()
        after.parent.mkdir()
        before.write_bytes(BASELINE)
        round_tripped = tostring(round_trip())
        after.write_bytes(round_tripped)
        launch = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "logix_project_mcp.server",
                "--project",
                str(before),
                "--compare-project",
                str(after),
            ],
        )
        async with (
            stdio_client(launch) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert "scope" in tools["compare_projects"].inputSchema["properties"]
            capabilities = await client.call_tool("get_capabilities")
            assert capabilities.structuredContent["comparison_project"] == (
                {"file": "Fixture.L5X", "format": "l5x"}
            )

            async def compare(**arguments):
                result = await client.call_tool("compare_projects", arguments)
                assert not result.isError, result.content
                return result.structuredContent

            unchanged = await compare()
            assert unchanged["changes"] == []
            assert unchanged["before"]["file"] == unchanged["after"]["file"]
            assert unchanged["before"]["controller"] == unchanged["after"]["controller"]
            assert unchanged["before"]["source_sha256"] == fingerprint(BASELINE)
            assert unchanged["after"]["source_sha256"] == fingerprint(round_tripped)
            assert unchanged["before"]["source_sha256"] != unchanged["after"]["source_sha256"]
            assert [item["qualified_name"] for item in unchanged["protected_components"]] == (
                ["Program:Main.Locked"]
            )

            candidate = changed()
            after.write_bytes(candidate)
            review = await compare()
            assert review["after"]["source_sha256"] == fingerprint(candidate)
            changes = {item["component"]["qualified_name"]: item for item in review["changes"]}
            assert set(changes) == (
                {
                    "Fixture",
                    "NewProgram",
                    "MainTask",
                    "OldTag",
                    "Value",
                    "Program:Main.Shared",
                    "Program:Main.NewTag",
                    "Program:Main.Ladder",
                    "Program:Main.Code",
                }
            )
            assert changes["OldTag"]["change"] == "removed"
            assert changes["Program:Main.NewTag"]["change"] == "added"
            assert 'TimeSlice="30"' in changes["Fixture"]["xml_diff"]
            assert 'ProjectSN="16#0000_0002"' in changes["Fixture"]["xml_diff"]
            assert 'Enabled="true"' in changes["Fixture"]["xml_diff"]
            assert 'Value="8"' in changes["Value"]["xml_diff"]
            assert 'Name="Spare"' in changes["MainTask"]["xml_diff"]
            assert (
                "-Rung 0  XIC(Shared)OTE(Ready);" in (changes["Program:Main.Ladder"]["source_diff"])
            )
            assert (
                "+Rung 0  XIO(Shared)OTE(Ready);" in (changes["Program:Main.Ladder"]["source_diff"])
            )
            assert "+Line 0    Value := 8;  " in changes["Program:Main.Code"]["source_diff"]
            assert "BASELINE_SECRET" not in str(review)
            assert "AFTER_SECRET" not in str(review)

            program = await compare(scope={"kind": "program", "program": "mAiN"})
            assert all(item["component"]["program"] == "Main" for item in program["changes"])
            controller = await compare(scope={"kind": "controller"})
            assert all(item["component"]["scope"] == "controller" for item in controller["changes"])
            added = await compare(scope={"kind": "program", "program": "NewProgram"})
            assert [(item["component"]["kind"], item["change"]) for item in added["changes"]] == (
                [("program", "added")]
            )

            for arguments, code in (
                ({"scope": {"kind": "program", "program": "Missing"}}, "not_found"),
                ({"scope": {"kind": "controller", "program": "Main"}}, "invalid_arguments"),
                ({"path": str(before)}, "invalid_arguments"),
            ):
                invalid = await client.call_tool("compare_projects", arguments)
                assert invalid.isError
                assert invalid.meta["logix-project-mcp/error"]["code"] == code

            assert before.read_bytes() == BASELINE
            assert after.read_bytes() == candidate
            duplicate = fromstring(candidate)
            SubElement(duplicate.find("Controller/Tags"), "Tag", Name="shared")
            after.write_bytes(tostring(duplicate))
            malformed = await client.call_tool("compare_projects")
            assert malformed.isError
            assert malformed.meta["logix-project-mcp/error"]["code"] == "invalid_project"
            after.unlink()
            absent = await client.call_tool("compare_projects")
            assert absent.isError
            assert absent.meta["logix-project-mcp/error"]["code"] == "project_unavailable"
            summary = await client.call_tool("get_project")
            assert not summary.isError, summary.content
            assert summary.structuredContent["source_sha256"] == fingerprint(BASELINE)
