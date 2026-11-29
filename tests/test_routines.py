import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import fromstring

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPORT = b"""<RSLogix5000Content SoftwareRevision="38.02" TargetType="Controller">
  <Controller Name="Sample"><Programs>
    <Program Name="Main"><Routines>
      <Routine Name="Ladder" Type="RLL"><Description>Ladder example</Description><RLLContent>
        <Rung Number="07" Type="N"><Comment><![CDATA[  Keep <this> comment
and its spacing  ]]></Comment><Text><![CDATA[  XIC(Ready)OTE(Done);  ]]></Text></Rung>
        <Rung Number="08" Type="N" />
      </RLLContent></Routine>
      <Routine Name="TextRoutine" Type="ST">
        <STContent OnlineEditType="Original">
          <Line Number="0"><![CDATA[  (* exact comment *)  ]]></Line>
          <Line Number="1"><![CDATA[\tIF Sample < 2 THEN  ]]></Line><Line Number="2" />
        </STContent>
        <STContent OnlineEditType="PendingEdits"><Line Number="1">pending</Line></STContent>
        <STContent OnlineEditType="TestEdits"><Line Number="1">tested</Line></STContent>
      </Routine>
      <Routine Name="Blocks" Type="FBD"><FBDContent SheetOrientation="Landscape">
        <Sheet Number="3"><Description>Sheet comment</Description>
          <Block ID="1" X="16" Y="25" Type="ADD" />
          <Wire FromID="1" FromParam="Dest" ToID="2" />
          <TextBox ID="3" X="100" Y="200"><Text><![CDATA[  diagram note  ]]></Text></TextBox>
        </Sheet>
      </FBDContent></Routine>
      <Routine Name="Chart" Type="SFC"><SFCContent>
        <Step ID="0" X="100" Y="150"><Action ID="1"><Body><STContent>
          <Line Number="0"><![CDATA[  Value := 1;  ]]></Line>
        </STContent></Body></Action></Step>
        <Transition ID="2" X="100" Y="225"><Condition><STContent><Line Number="0">Ready</Line></STContent></Condition></Transition>
        <DirectedLink FromID="0" ToID="2" />
      </SFCContent></Routine>
      <EncodedData EncodedType="Routine" Name="Vendor" Type="FBD">
        <Description>Visible description</Description>ENCODED_PAYLOAD
      </EncodedData>
      <Routine Name="Locked" Type="ST"><STContent><Line>PROTECTED_TEXT</Line></STContent>
        <EncryptedContent>LOCKED_PAYLOAD</EncryptedContent>
      </Routine>
      <Routine Name="Unknown" Type="Custom"><CustomContent>Raw fallback</CustomContent></Routine>
      <Routine Name="MissingContent" Type="ST" />
      <Routine Name="Empty" Type="ST"><STContent /></Routine>
    </Routines></Program>
    <Program Name="Other"><Routines>
      <Routine Name="Ladder" Type="RLL"><RLLContent><Rung Number="0"><Text>Other program</Text></Rung></RLLContent></Routine>
    </Routines></Program>
  </Programs></Controller>
</RSLogix5000Content>"""


@pytest.mark.anyio
async def test_inspection_over_stdio():
    with TemporaryDirectory() as directory:
        project = Path(directory) / "Routines.L5X"
        project.write_bytes(EXPORT)
        fingerprint = hashlib.sha256(EXPORT).hexdigest()
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "logix_project_mcp.server", "--project", str(project)],
        )
        async with (
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            tool = tools["read_routine"]
            assert set(tool.inputSchema["required"]) == {"program", "routine"}
            assert "inspection" in tool.outputSchema["required"]
            summary = await client.call_tool("get_project")
            assert not summary.isError, summary.content
            assert {"name": "Vendor", "type": "FBD"} in (
                summary.structuredContent["programs"][0]["routines"]
            )

            async def read(routine, program="Main", status="readable"):
                result = await client.call_tool(
                    "read_routine", {"program": program, "routine": routine}
                )
                assert not result.isError, result.content
                assert result.structuredContent["source_sha256"] == fingerprint
                inspection = result.structuredContent["inspection"]
                assert inspection["status"] == status
                assert inspection["routine"].casefold() == routine.casefold()
                assert inspection["program"].casefold() == program.casefold()
                assert result.content[0].text == (
                    result.structuredContent["result"] or inspection["message"]
                )
                return result.structuredContent

            ladder = await read("ladder", "main")
            inspection = ladder["inspection"]
            assert inspection["qualified_name"] == "Program:Main.Ladder"
            assert (inspection["language"], inspection["description"]) == ("RLL", "Ladder example")
            rungs = inspection["sections"][0]["rungs"]
            assert rungs[0] == (
                {
                    "number": "07",
                    "type": "N",
                    "text": "  XIC(Ready)OTE(Done);  ",
                    "comment": "  Keep <this> comment\nand its spacing  ",
                }
            )
            assert (
                fromstring(ladder["result"]).findtext("RLLContent/Rung/Text") == (rungs[0]["text"])
            )
            assert rungs[1]["text"] is None
            assert rungs[1]["comment"] is None
            other = (await read("Ladder", "Other"))["inspection"]
            assert other["qualified_name"] == "Program:Other.Ladder"
            assert other["sections"][0]["rungs"][0]["text"] == "Other program"

            st = (await read("TextRoutine"))["inspection"]
            assert st["language"] == "ST"
            original, pending, tested = st["sections"]
            assert original["lines"] == (
                [
                    {"number": "0", "text": "  (* exact comment *)  "},
                    {"number": "1", "text": "\tIF Sample < 2 THEN  "},
                    {"number": "2", "text": ""},
                ]
            )
            assert [section["attributes"]["OnlineEditType"] for section in st["sections"]] == (
                ["Original", "PendingEdits", "TestEdits"]
            )
            assert pending["lines"][0]["text"] == "pending"
            assert tested["lines"][0]["text"] == "tested"

            fbd = (await read("Blocks"))["inspection"]
            assert fbd["language"] == "FBD"
            (sheet,) = fbd["sections"][0]["elements"]
            assert (sheet["kind"], sheet["attributes"]["Number"]) == ("Sheet", "3")
            description, block, wire, text_box = sheet["children"]
            assert description["text"] == "Sheet comment"
            assert (block["attributes"]["X"], block["attributes"]["Y"]) == ("16", "25")
            assert wire["attributes"] == {"FromID": "1", "FromParam": "Dest", "ToID": "2"}
            assert text_box["children"][0]["text"] == "  diagram note  "

            sfc = (await read("Chart"))["inspection"]
            assert sfc["language"] == "SFC"
            step, transition, link = sfc["sections"][0]["elements"]
            assert (step["kind"], transition["attributes"]["Y"]) == ("Step", "225")
            action = step["children"][0]
            (body,) = action["children"]
            (content,) = body["children"]
            assert content["children"][0]["text"] == "  Value := 1;  "
            assert link["attributes"] == {"FromID": "0", "ToID": "2"}

            for name, description in (("Vendor", "Visible description"), ("Locked", None)):
                protected = await read(name, status="protected")
                assert protected["inspection"]["sections"] == []
                assert protected["inspection"]["description"] == description
                assert protected["result"] == ""
                assert protected["inspection"]["message"] is not None

            unsupported = await read("Unknown", status="unsupported")
            assert "Raw fallback" in unsupported["result"]
            assert unsupported["inspection"]["sections"] == []
            absent = (await read("MissingContent", status="unsupported"))["inspection"]
            assert "STContent" in absent["message"]
            empty = (await read("Empty"))["inspection"]
            assert empty["sections"] == [{"attributes": {}, "lines": []}]
        assert project.read_bytes() == EXPORT
