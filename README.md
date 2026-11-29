# logix-project-mcp

A local Model Context Protocol (MCP) server for saved Rockwell Studio 5000 Logix Designer projects. Ask your coding agent to find a tag reference, explain a saved rung, compare two saves, or preview an offline change. For a reviewed routine description, you can open a separate ACD copy in Studio. These workflows use saved files and run without a physical PLC. [Operator guide](docs/support.md) · [Tested builds and release notes](docs/release-notes.md)

## Quick start

Use **Codex CLI** or **Claude Code** to find a tag reference and read its rung in the included synthetic project. You need Python 3.12+ with pip and venv, and a client configured to run model prompts. The MCP server reads this sample locally without Studio 5000 or the Rockwell SDK. [Sample L5X](examples/QuickStart.L5X)

If you already have a checkout, open its root directory. For a new checkout, run:

```sh
git clone https://github.com/sergiogallegos/logix-project-mcp.git
cd logix-project-mcp
```

### 1. Install from the checkout

Run one block from the repository root. Keep the shell open for the registration step.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
$logix_python = (Resolve-Path .venv/Scripts/python.exe).Path
$logix_project = (Resolve-Path examples/QuickStart.L5X).Path
& $logix_python -m pip install .
& $logix_python -m logix_project_mcp.doctor --project $logix_project
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
logix_python="$(pwd -P)/.venv/bin/python"
logix_project="$(pwd -P)/examples/QuickStart.L5X"
"$logix_python" -m pip install .
"$logix_python" -m logix_project_mcp.doctor --project "$logix_project"
```

Look for `[PASS] MCP SDK-free launch`. The doctor starts a local server and calls `get_project` through MCP. If it fails, use the reported diagnostic before configuring the client. [Troubleshooting](docs/support.md)

### 2. Register in your coding agent

Choose one block. Both work in PowerShell and POSIX shells using the absolute paths set above. The name `logix-quickstart` identifies this sample connection.

**Codex CLI** saves the registration in your Codex configuration. [Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```sh
codex mcp add logix-quickstart -- "$logix_python" -m logix_project_mcp.server --project "$logix_project"
codex mcp get logix-quickstart
```

**Claude Code** uses a private registration scoped to the current project directory. Run this block in the workspace where you will start Claude. [Claude Code MCP documentation](https://code.claude.com/docs/en/mcp)

```sh
claude mcp add --transport stdio --scope local logix-quickstart -- "$logix_python" -m logix_project_mcp.server --project "$logix_project"
claude mcp get logix-quickstart
```

### 3. Verify a tool call

Start a fresh session of the client you configured and try this prompt.

> Using the logix-quickstart MCP tools, where is the controller tag SampleReady used? Report the controller, saved-file SHA-256, program, routine, rung number and exact ladder text. Verify the rung against the saved routine.

The expected controller is `QuickStart`. The reference is in `MainProgram.MainRoutine`, rung `0`, with saved text `XIC(SampleReady)OTE(SampleLamp);`. To check the fingerprint independently, compare it with the SHA-256 of `examples/QuickStart.L5X`. [Tool arguments and results](docs/mcp-contract.md)

For a real inspection, register the engineer-selected full export under `logix-project-mcp` using its absolute path. For a workstation that switches projects through Studio, configure a shared selection file. Native `.ACD` and `.L5K` reads require the licensed Rockwell SDK on Windows. [Shared selection](#share-a-project-from-windows) · [Native requirements](#requirements) · [Install from a wheel](#install)

## Supported projects

| Format | How the server reads it |
| --- | --- |
| `.ACD` | Opens a temporary copy with the Rockwell SDK and inspects its `.L5X` export |
| `.L5K` | Imports a temporary copy with the same SDK and inspects its `.L5X` export |
| `.L5X` | Parses a temporary copy of a full project export without the Rockwell SDK |

Each inspection tool takes a fresh snapshot of the selected saved file. Its successful structured response includes `source_sha256`, the SHA-256 of the saved bytes used for that read. Use it to match results from the same saved version. If the file changes during copying, retry after the save completes. The [Windows sharing helper](docs/studio-5000-integration.md#share-and-refresh) can change the selection in a running MCP session from the Studio 5000 Tools menu. Documentation changes can be [previewed and validated](docs/mcp-contract.md#offline-change-proposals) and written to a separate UTF-8 full L5X when export is enabled.

For an unused, private decimal DINT in controller or program scope, preview creation, a saved value change, rename, or removal through MCP. The installed local review command displays the before/after values and writes a new full L5X on approval. [Offline tag edit walkthrough](docs/mcp-contract.md#private-dint-tag-edits)

You can also create an uncalled Ladder or Structured Text routine that assigns one integer literal to a private program DINT. For an existing routine of that form, preview a new literal and approve a separate full L5X copy. [Offline routine edit walkthrough](docs/mcp-contract.md#offline-routine-edits)

On Windows, you can approve a description change for one routine in a saved ACD. The local command imports the component into a temporary ACD, reopens it with the SDK, and publishes `Reviewed.ACD`, `Routine.L5X` and their approval record together. Keep the returned `review_id` separately. Use it to recheck the files, then open the complete ACD or import the routine into a separate offline working copy. The Studio walkthrough covers pending edits and same-name routine conflicts. [Native review command](docs/mcp-contract.md#reviewed-native-outputs) · [Open or import in Studio](docs/studio-5000-integration.md#open-a-reviewed-acd-or-import-its-routine)

Native review also builds a disposable copy before publication when the project revision supports the SDK compiler. To check a reviewed full L5X or recheck an ACD, run `logix-project-mcp-check-build` with the artifact path and SHA-256 from its receipt. The result includes compiler diagnostics or identifies when a manual Studio verification is required. [Build checks and exit codes](docs/compatibility.md#offline-controller-build)

Native inspections reuse a validated SDK export on subsequent calls in the same MCP session when the selected path and source SHA-256 match. A new save with changed bytes triggers a new export. The cache is bounded and held in memory.

For measured startup, search, comparison and native read times, see the [inspection performance report](docs/performance.md). It includes memory targets and commands to repeat the measurements on your host.

Saved-project information is not a live controller observation. See the [read-only diagnostics feasibility review](docs/diagnostics-feasibility.md) for the SDK capability assessment and an offline simulated example. No live diagnostics tools are exposed.

See the [compatibility matrix](docs/compatibility.md) for tested formats and revisions, SDK requirements, and instructions to reproduce the checks.

## Requirements

For a full `.L5X` export, install **Python 3.12 or later** with `pip` and `venv`, and use an MCP client that can launch a local stdio server. The Python MCP SDK and XML parser install with the server.

For **Studio 5000 v39** native projects on Windows, install **Logix Designer SDK 3.00.00** and its **3.0.0 Windows x64 wheel** into the Python environment that runs MCP. Rockwell lists Python 3.12 through 3.14, .NET 10, FactoryTalk Linx, FactoryTalk Services Platform and FactoryTalk Activation. The activation feature version must cover the project's Logix Designer major version. [Rockwell SDK downloads](https://compatibility.rockwellautomation.com/Pages/Downloads.aspx?c=118&pid=51872) · [Workstation evidence](docs/compatibility.md#verified-reads)

For native project reads, format conversions, and component exports with the Rockwell SDK 2.02.00, also install:

- **Windows** and **Studio 5000 Logix Designer** 31 or later, with the version needed to open the selected project.
- **Logix Designer SDK 2.02.00** and its **Python 2.0.2 wheel**. Rockwell requires a **Professional Edition license or toolkit** to activate this SDK. This wheel supports Python **3.12 and 3.13**.
- **FactoryTalk Linx**, **FactoryTalk Services Platform**, and **FactoryTalk Activation 4.04 or later**.
- The SDK installer supplies the **x86 .NET 10, .NET Desktop 10, and ASP.NET Core 10 runtimes** for its Windows components. The Python client also needs a .NET runtime that matches Python's process architecture. The example MCP configuration below uses 64-bit Python and an x64 .NET 10 installation.

See the [Rockwell SDK 2.02.00 requirements](https://compatibility.rockwellautomation.com/GeneratedReleaseNote.aspx?v1=66601) for operating system versions and vendor prerequisites.

## Development

Use Python 3.12+ and uv for a reproducible checkout. Run these commands from the repository root.

```sh
uv sync --locked --extra dev
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync pyright
uv run --no-sync python -m pytest
```

For plain pip development, activate a virtual environment and run `python -m pip install -e ".[dev]"`. The install instructions below cover the runtime wheel. [Development and clean-wheel checks](BUILD.md)

## Install

For a hosted build, download the `python-wheel` artifact from the CI run for your chosen commit and extract it to a folder named `dist`. Development wheels can share the same package version. Match the commit or wheel SHA-256 to the workflow you need. To install directly from this checkout, use the quick start. [Tested build identities](docs/release-notes.md)

From PowerShell in the parent of `dist`, install the wheel into a dedicated environment.

```powershell
py -3.12 -m venv .venv
$wheel = (Get-Item .\dist\logix_project_mcp-*.whl).FullName
.\.venv\Scripts\python.exe -m pip install $wheel
.\.venv\Scripts\python.exe -m pip check
```

For `.ACD` or `.L5K`, install the Rockwell wheel into the same environment. Adjust the wheel filename for your installation.

```powershell
$sdk = Join-Path $env:PUBLIC 'Documents\Studio 5000\Logix Designer SDK\python\logix_designer_sdk-3.0.0-py3-none-win_amd64.whl'
.\.venv\Scripts\python.exe -m pip install $sdk
```

The wheel includes the Windows sharing helper and the `logix-project-mcp-menu` installer. Keep the environment at a stable path for the Studio menu and MCP client. [Studio menu setup](docs/studio-5000-integration.md#install-send-current-project-to-agent) · [Upgrades and removal](BUILD.md#upgrade-or-remove-a-wheel-installation)

### Verify a wheel installation

1. Install the wheel in a dedicated environment using the [installation commands](#install). A full project L5X export works without Studio or the Rockwell SDK. For a saved ACD or L5K, also complete the Windows SDK and license setup under [Requirements](#requirements).
2. In PowerShell, set `$sample` to an existing full project export and run the installed diagnostic. The example uses the optional Rockwell sample pack. If you have your own full L5X, substitute its absolute path.

   ```powershell
   $sample = Join-Path $env:PUBLIC 'Documents\Studio 5000\Samples\DayOfWeek.L5X'
   .\.venv\Scripts\logix-project-mcp-doctor.exe --project $sample
   Get-FileHash -Algorithm SHA256 -LiteralPath $sample
   ```

   Look for `[PASS] MCP SDK-free launch` and the project software revision. For the native path, pass the saved ACD or L5K to the same command and look for `[PASS] MCP inherited launch`.
3. Configure your [stdio client](#connect-an-agent) with the environment's Python and the absolute sample path, then start the connection. Ask it to call `get_project` and show `controller`, `software_revision`, `programs`, and `source_sha256`. Compare the hash with the PowerShell result, ignoring letter case. Pick a program and routine from the returned tree and ask it to call `read_routine` with those names. For a selection that follows your Studio menu actions, use the [shared-selection setup](#share-a-project-from-windows).

## Connect an agent

Add a local stdio server in your MCP client. Replace both paths in the `mcpServers` example with the absolute paths on your machine. For `.ACD` or `.L5K` on a standard 64-bit Windows setup, forward the value of `$env:ProgramFiles` from the Windows session where the SDK works. A client with full environment inheritance can use that existing value.

```json
{
  "mcpServers": {
    "logix-project-mcp": {
      "command": "C:/path/to/logix-project-mcp/.venv/Scripts/python.exe",
      "args": ["-m", "logix_project_mcp.server", "--project", "C:/path/to/Sample.L5X"],
      "env": { "ProgramFiles": "C:\\Program Files" }
    }
  }
}
```

| Tool | Response |
| --- | --- |
| `get_capabilities` | Contract version, selected file, and format requirements |
| `get_project` | Controller metadata and the program and routine tree |
| `get_inventory` | Controller, task schedules, programs, scoped tags, modules, user-defined types, and Add-On Instruction metadata |
| `list_tags` | Names, data types, and descriptions for controller tags or a specified program's tags |
| `read_routine` | Saved routine source, language-specific sections, and protection status |
| `search_project` | Scoped declarations, comments, and resolved references matching a query |
| `find_references` | Locations that refer to a specific declaration, including through alias chains |
| `preview_tag_edit` | Source-bound before/after preview of one private DINT tag edit for local approval |
| `preview_routine_edit` | Program-scoped before/after source for one Ladder or Structured Text assignment |
| `preview_change_proposal` | Typed, source-bound before-and-after previews for controller, program, tag, and Ladder/ST routine descriptions, with approval identity |
| `validate_change_proposal` | Check the reviewed preview and identity against the current saved project |
| `create_documentation_copy` | A new UTF-8 full `.L5X` copy containing reviewed description changes only, when export is enabled |
| `verify_documentation_copy` | Verify existing documentation artifact bytes against the reviewed proposal and retained hash; reports that vendor verification was not performed |
| `compare_projects` | Scoped changes between the selected project and configured candidate |
| `export_project` | A new full `.L5X` or `.L5K` file, or a component `.L5X`, in your chosen directory |

To enable comparison, add `--compare-project` followed by the candidate path in the MCP configuration's `args` array.

The documentation workflow rejects exports with recognized safety-class or safety-signature indicators. The original saved-project inspection tools remain available. See the [verification and preservation limits](docs/compatibility.md#documentation-verification) for the distinction between exact-artifact and vendor checks.

To finalize a staged documentation copy, use the local interactive `logix-project-mcp-review` command. It presents the exact proposal and verifies the source and artifact both before and after confirmation. See [local review and approval](docs/mcp-contract.md#local-review-and-approval).

Before opening an approved full L5X in Studio 5000, run `logix-project-mcp-review --check REVIEW_ID --project Source.L5X Reviewed.L5X` with the ID retained at approval. It verifies the current files and reports the absolute path to open. [Open a reviewed documentation copy](docs/studio-5000-integration.md#open-a-reviewed-full-l5x-documentation-copy)

To enable export, add `--export-dir` followed by an existing directory you choose. Ask the agent for a new filename in that directory, such as `Review.L5X`. The tool reads a snapshot of the selected project and preserves existing files. Copying a full `.L5X` to a new `.L5X` keeps its exact bytes and works without the SDK. Converting formats and exporting components use the Rockwell SDK on Windows.

### Share a project from Windows

For Codex, use the [direct registration walkthrough](docs/studio-5000-integration.md#connect-codex) to configure the local server once with a persistent selection file. Open a new Codex session after registration.

To switch projects in an existing MCP connection, replace `--project` and its path with `--selection-file` and an absolute JSON path chosen by you, for example `C:/Users/YourName/AppData/Local/logix-project-mcp/selection.json`. Use the same path when launching the local helper. The helper creates the selection file on the first successful share.

```powershell
$selection = Join-Path $env:LOCALAPPDATA 'logix-project-mcp\selection.json'
.\.venv\Scripts\python.exe -m logix_project_mcp.share --selection-file $selection --dialog
```

Choose a saved project in the file picker. Alternatively, supply a project path as the last argument. After saving in Studio 5000, the server reads the new saved bytes on the next request. Run the helper with `--refresh` to verify and share the previous selection again. [Windows sharing walkthrough](docs/studio-5000-integration.md#share-and-refresh)

Install **Send Current Project to Agent** in Studio 5000 from administrator PowerShell using the same selection-file path. The installer preserves other Custom Tools entries and creates a backup for each change. [Installation and removal](docs/studio-5000-integration.md#install-send-current-project-to-agent)

```powershell
.\.venv\Scripts\python.exe -m logix_project_mcp.custom_tools install --selection-file $selection
```

See the [MCP tool contract](docs/mcp-contract.md) for arguments, structured results, and error codes.

## Check the installation

To follow a saved sample from sharing through a reviewed routine description and Studio import, use the [offline acceptance walkthrough](docs/engineer-acceptance.md).

Run `logix-project-mcp-doctor` from the same Windows PowerShell session you use to launch your MCP client. Without a project, it reports Python architecture, package versions, standard Logix Designer installations, .NET runtimes, and the local SDK service. Pass a saved sample to test an actual `get_project` call over MCP stdio. You can also invoke it directly from the virtual environment:

```powershell
.\.venv\Scripts\python.exe -m logix_project_mcp.doctor
.\.venv\Scripts\python.exe -m logix_project_mcp.doctor --project 'C:\path\to\Sample.ACD' --compare-launch-env
```

The comparison tries the inherited Windows environment first. It then tries the Python MCP client's reduced environment with `ProgramFiles` and any existing `DOTNET_ROOT` forwarded. If the inherited launch passes and the reduced launch warns about a timeout, configure your client to inherit the working environment. For a nonstandard .NET installation, set `DOTNET_ROOT` to the runtime matching Python's architecture and repeat the check before updating your client environment.

Pass a full `.L5X` export with `--project` to test the SDK-free path. The diagnostic prints setup and launch results without printing project contents or environment values. Its exit code is `0` when the requested primary checks pass and `1` when a required check or primary MCP probe fails. A failed reduced comparison prints a warning when the inherited launch passes.

If a tool reports `invalid_project`, check the XML line and column when provided, or re-export a full L5X with a supported encoding and without a document type declaration. For `project_unavailable`, check read access and retry after the file is unlocked. The running MCP session can read the corrected file on the next request. Native SDK failures include a setup hint or worker exit code. [Tool error codes](docs/mcp-contract.md#tool-errors)

## Contribute

See [BUILD.md](BUILD.md) for local and CI checks, [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidance, and [AGENTS.md](AGENTS.md) for the source map and agent skills. The [product task board](docs/agents/board.md) tracks the path to 1.0. The server is [MIT-licensed](LICENSE). The Rockwell SDK is installed separately.
