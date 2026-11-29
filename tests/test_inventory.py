import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPORT = b"""<RSLogix5000Content SoftwareRevision="38.02" TargetType="Controller">
  <Controller Name="Sample" ProcessorType="1756-L85E" MajorRev="38" MinorRev="11">
    <Description>Inventory sample</Description>
    <DataTypes>
      <DataType Name="Part" Class="User" Family="NoFamily"><Members>
        <Member Name="Backing" DataType="SINT" Dimension="0" Hidden="true" />
        <Member Name="Valid" DataType="BIT" Target="Backing" BitNumber="2" Hidden="false" />
      </Members></DataType>
      <DataType Name="ModuleInput" Class="IO" />
    </DataTypes>
    <Modules><Module Name="Local" CatalogNumber="1756-L85E" Major="38" Minor="11">
      <Ports><Port Id="1" Address="0" Type="ICP" Upstream="false" /></Ports>
    </Module><Module Name="InputModule" ParentModule="Local" ParentModPortId="1" Inhibited="true" /></Modules>
    <AddOnInstructionDefinitions>
      <AddOnInstructionDefinition Name="Filter" Revision="1.2" Vendor="Sample Vendor">
        <Parameters><Parameter Name="Input" DataType="REAL" Usage="Input" Required="true" Visible="true" /></Parameters>
      </AddOnInstructionDefinition>
      <EncodedData EncodedType="AddOnInstructionDefinition" Name="VendorBlock" Revision="2.0">
        <Description>Public instruction description</Description>
        ENCODED_INSTRUCTION_BYTES
      </EncodedData>
      <AddOnInstructionDefinition Name="LockedBlock" IsEncrypted="true">
        <EncryptedAOIContent>LOCKED_INSTRUCTION_BYTES</EncryptedAOIContent>
      </AddOnInstructionDefinition>
    </AddOnInstructionDefinitions>
    <Tags><Tag Name="Shared" DataType="Part" TagType="Base"><Data>SAVED_TAG_VALUE</Data></Tag></Tags>
    <Programs>
      <Program Name="Main" MainRoutineName="Run" Disabled="false">
        <Tags><Tag Name="Shared" TagType="Alias" AliasFor="Local:1:I.Data.0" /></Tags>
        <Routines>
          <Routine Name="Run" Type="RLL"><RLLContent><Rung><Text>VISIBLE_LOGIC_BODY</Text></Rung></RLLContent></Routine>
          <EncodedData EncodedType="Routine" Name="VendorLogic" Type="SFC">ENCODED_ROUTINE_BYTES</EncodedData>
          <Routine Name="Locked" Type="ST"><EncryptedContent>LOCKED_ROUTINE_BYTES</EncryptedContent></Routine>
        </Routines>
        <ChildPrograms><ChildProgram Name="Child" /></ChildPrograms>
      </Program>
      <Program Name="Diagnostics"><Tags><Tag Name="Shared" DataType="BOOL" /></Tags>
        <Routines><Routine Name="Run" Type="ST" /></Routines>
      </Program>
      <Program Name="Child" />
    </Programs>
    <Tasks>
      <Task Name="Fast" Type="PERIODIC" Rate="2.500" Priority="4" Watchdog="100" InhibitTask="false">
        <ScheduledPrograms><ScheduledProgram Name="Diagnostics" /><ScheduledProgram Name="Main" /></ScheduledPrograms>
      </Task>
      <Task Name="Triggered" Type="EVENT"><EventInfo EventTrigger="Consumed Tag" EventTag="Shared" EnableTimeout="true" /></Task>
    </Tasks>
  </Controller>
</RSLogix5000Content>"""


@pytest.mark.anyio
async def test_inventory_over_stdio():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "Sample.L5X"
        path.write_bytes(EXPORT)
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "logix_project_mcp.server", "--project", str(path)],
        )
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            tool = tools["get_inventory"]
            assert tool.inputSchema["properties"] == {}
            assert "programs" in tool.outputSchema["required"]
            invalid = await client.call_tool("get_inventory", {"program": "Main"})
            assert invalid.isError
            assert invalid.meta["logix-project-mcp/error"]["code"] == "invalid_arguments"

            response = await client.call_tool("get_inventory")
            assert not response.isError, response.content
            inventory = response.structuredContent
            assert json.loads(response.content[0].text) == inventory
            assert inventory["file"] == "Sample.L5X"
            assert inventory["format"] == "l5x"
            assert inventory["software_revision"] == "38.02"
            assert inventory["source_sha256"] == hashlib.sha256(EXPORT).hexdigest()
            assert inventory["controller"] == (
                {
                    "name": "Sample",
                    "description": "Inventory sample",
                    "processor_type": "1756-L85E",
                    "major_revision": "38",
                    "minor_revision": "11",
                }
            )
            periodic, event = inventory["tasks"]
            assert periodic["scheduled_programs"] == ["Diagnostics", "Main"]
            assert (periodic["rate"], periodic["priority"], periodic["watchdog"]) == (
                "2.500",
                "4",
                "100",
            )
            assert periodic["inhibited"] is False
            assert periodic["event"] is None
            assert event["event"] == (
                {"trigger": "Consumed Tag", "tag": "Shared", "timeout_enabled": True}
            )
            assert event["scheduled_programs"] == []
            assert event["rate"] is None

            main, diagnostics, child = inventory["programs"]
            tag = inventory["controller_tags"][0]
            assert (tag["scope"], tag["qualified_name"], tag["data_type"]) == (
                "controller",
                "Shared",
                "Part",
            )
            assert main["tags"][0]["scope"] == "program"
            assert main["tags"][0]["qualified_name"] == "Program:Main.Shared"
            assert main["tags"][0]["alias_for"] == "Local:1:I.Data.0"
            assert diagnostics["tags"][0]["qualified_name"] == "Program:Diagnostics.Shared"
            assert main["child_programs"] == ["Child"]
            assert child["tags"] == []
            assert child["routines"] == []
            assert child["main_routine"] is None
            assert main["main_routine"] == "Run"
            assert diagnostics["routines"][0]["qualified_name"] == "Program:Diagnostics.Run"
            assert [(item["qualified_name"], item["protected"]) for item in main["routines"]] == (
                [
                    ("Program:Main.Run", False),
                    ("Program:Main.VendorLogic", True),
                    ("Program:Main.Locked", True),
                ]
            )

            local, child_module = inventory["modules"]
            assert local["catalog_number"] == "1756-L85E"
            assert local["ports"] == (
                [{"id": "1", "address": "0", "type": "ICP", "upstream": False}]
            )
            assert (child_module["parent_module"], child_module["parent_port_id"]) == ("Local", "1")
            assert child_module["inhibited"] is True
            (data_type,) = inventory["user_defined_types"]
            assert data_type["name"] == "Part"
            backing, bit = data_type["members"]
            assert backing["hidden"] is True
            assert (bit["data_type"], bit["target"], bit["bit_number"]) == ("BIT", "Backing", "2")
            clear, encoded, locked = inventory["add_on_instructions"]
            assert (clear["name"], clear["revision"], clear["protected"]) == (
                "Filter",
                "1.2",
                False,
            )
            assert clear["parameters"][0]["required"] is True
            assert (encoded["name"], encoded["revision"], encoded["protected"]) == (
                "VendorBlock",
                "2.0",
                True,
            )
            assert encoded["description"] == "Public instruction description"
            assert encoded["parameters"] == []
            assert locked["protected"] is True
            for payload in (
                "SAVED_TAG_VALUE",
                "VISIBLE_LOGIC_BODY",
                "ENCODED_INSTRUCTION_BYTES",
                "LOCKED_INSTRUCTION_BYTES",
                "ENCODED_ROUTINE_BYTES",
                "LOCKED_ROUTINE_BYTES",
            ):
                assert payload not in response.content[0].text
            assert path.read_bytes() == EXPORT

            minimal = b'<RSLogix5000Content><Controller Name="Empty" /></RSLogix5000Content>'
            path.write_bytes(minimal)
            response = await client.call_tool("get_inventory")
            assert not response.isError, response.content
            inventory = response.structuredContent
            assert inventory["software_revision"] is None
            assert inventory["controller"]["processor_type"] is None
            for section in (
                "tasks",
                "programs",
                "controller_tags",
                "modules",
                "user_defined_types",
                "add_on_instructions",
            ):
                assert inventory[section] == []
            assert inventory["source_sha256"] == hashlib.sha256(minimal).hexdigest()
