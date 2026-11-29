# Format and revision compatibility

Save changes in Studio 5000 before inspecting or exporting a project. The menu shares the saved path from the window where you invoke it. Pending changes first become visible to MCP after Save. [Observed desktop behavior](studio-5000-integration.md#observed-desktop-behavior)

| Selected input | Read, compare and preview descriptions | Export | Create a reviewed documentation copy |
| --- | --- | --- | --- |
| Full project L5X | SDK-free | Full L5X byte copy without SDK. Format conversion and component export require the Windows SDK. | Stage and verify a separate full UTF-8 L5X from a full UTF-8 L5X source. |
| Saved ACD | Windows with the licensed SDK and matching Studio revision | Full L5X, full L5K or a supported component L5X | Approve one routine description and publish a new ACD plus routine L5X. For other descriptions, select a full L5X export and preview against it. |
| Saved L5K | Windows with the licensed SDK and matching Studio revision | Full L5X, full L5K or a supported component L5X | Export a full L5X, select that file, then create a fresh proposal against it. |
| Component L5X | Project selection requires a full controller project | Supported as an export destination for selected components | The native review command produces a routine component from the selected ACD. |

The full-L5X documentation workflow covers existing controllers, programs, scoped tags, and readable Ladder or Structured Text routines. A separate local review command supports creating, changing the saved value of, renaming, and removing private, unreferenced decimal DINT tags on full UTF-8 L5X copies. The Windows SDK reopened a synthetic revision 38.02 copy containing a newly created controller tag with value −17. [Tag edit limits](mcp-contract.md#private-dint-tag-edits) · [Description operations](mcp-contract.md#offline-change-proposals) · [Studio documentation import and readback](agents/handoff.md#2026-11-25--lpm-043--in-progress--codex-on-main)

For routine edits, the SDK reopened a synthetic revision 38.02 full L5X containing an updated Ladder `MOVE` and an updated Structured Text assignment. Both returned the expected literal and private program DINT. A revision 35.00 synthetic XML test covers the older `MOV` spelling. Executable edits produce full L5X copies. Paired native outputs support routine descriptions. [Supported routine edits](mcp-contract.md#offline-routine-edits) · [Native review walkthrough](mcp-contract.md#reviewed-native-outputs)

## Verified reads

The native tests used Python 3.12.10 x64 on Windows with the matching Studio version installed. The v39 workstation ran Windows build 26300. The v38 workstation ran build 26200 with .NET 10.0.11. Full L5X inspection also ran in a separate Python environment without the Rockwell wheel. [v39 acceptance record](agents/handoff.md#2026-11-28--lpm-043--coding-agent-acceptance-on-windows-v39) · [Earlier Windows smoke tests](agents/handoff.md)

| Saved project revision | Sample | Rockwell Python wheel | Observed result |
| --- | --- | --- | --- |
| 39.00 | Synthetic 1756-L85E ACD | 3.0.0 | Shared and inspected ST, previewed a routine description, compared the reviewed ACD and reopened it in Studio. |
| 39.00 | L5K exported from that ACD | 3.0.0 | Shared and read the same ST routine, exported a full L5X and verified the reviewed description and original ST on readback. |
| 38.02 | Synthetic ACD and its L5K export | 2.0.2 | Read the controller and saved project fingerprint from each format. |
| 38.02 | Full L5X | SDK-free | Listed controller tags in a synthetic export. In the quick-start sample, Codex found the controller tag and read its Ladder rung. |
| 35.00 | Sample ACD and its L5K export | 2.0.2 | Read each with `get_project`. |
| 17.00 | Rockwell's full `DayOfWeek.L5X` sample | SDK-free | Read the controller, tags in both scopes and saved routine. |

Each successful read returned `source_sha256` matching the selected file's hash. The selected files kept their original hashes after the checks. `get_project` returned the software revisions shown here in `software_revision`.

GitHub CI checks SDK-free synthetic `.L5X` reads on Windows and Ubuntu with Python 3.12 and 3.13. [CI test matrix](../.github/workflows/ci.yml)

## Verified exports

With Rockwell Python wheel 2.0.2, revision 38.02 `.ACD` and `.L5K` inputs each produced full `.L5X` and `.L5K` files through `export_project`. The Logix Designer SDK reopened all four artifacts and recovered the saved controller and Structured Text routine. Component exports exercised a program, an equipment phase, a routine, a user-defined data type, an Add-On Instruction, and a two-rung ladder selection. The SDK imported the exported routine into a separate project copy and reported zero errors or warnings. An occupied destination and a missing routine returned tool errors. The source, existing destination, and unrelated file retained their SHA-256 hashes. The SDK-free wheel also passed a byte-for-byte copy of a full `.L5X`.

Logix Designer desktop imported the full `.L5X` exported from `.ACD` and created a separate `.ACD` from it.

## Documentation verification

The SDK-free `verify_documentation_copy` checks exact correspondence to the reviewed description proposal and returns `vendor_verification: "not_performed"`. Synthetic preservation tests cover ordinary and encoded AOIs, protected routines, and rejection of recognized safety signatures or safety-class content. These are XML checks, not a vendor build, safety-signature validation, or import qualification.

On the Windows 11 / SDK wheel 2.0.2 host, a separate vendor smoke check used the SDK-created synthetic revision 38.02 full L5X. The MCP generated and verified a separate copy containing a controller description. The SDK opened and re-exported a scratch copy of the artifact. Its actual CDATA content matched the reviewed description, the revision and other inventory fields matched the source, and the source and artifact retained their exact hashes. The initial naive text comparison differed by the two line breaks that the vendor emits outside CDATA; the follow-up checked the actual CDATA text and passed. This is one standard-project SDK reopen test, not a project build or evidence for every description type, revision, or protected/safety project.

To repeat this optional test, use only a synthetic full L5X sample from the matching installed revision and set `LOGIX_PROJECT_MCP_TEST_DOCUMENTATION_L5X` to its path. Run `python -m pytest tests/test_documentation_vendor.py -v` in the SDK-enabled environment. The test uses temporary copies and does not perform a build or contact a controller.

## Offline controller build

Run the local checker on a reviewed full L5X or ACD. Use the SHA-256 from the corresponding review receipt (`artifact_sha256` for full L5X or `sha256.acd` for native output). The checker verifies that fingerprint, runs the vendor compiler on a private copy, then rechecks the artifact before returning its result.

```powershell
.\.venv\Scripts\logix-project-mcp-check-build.exe 'C:\Reviews\Reviewed.ACD' --sha256 $artifactSha256
```

| Result | Exit | Meaning |
| --- | --- | --- |
| `passed` | 0 | Logix Designer opened and built the full project. Inspect any warnings in `diagnostics`. |
| `failed` | 1 | Studio reported an open, import or compiler error. The report includes available vendor diagnostics. File, worker and configuration errors also exit 1 with an explanation on stderr. |
| `manual_required` | 2 | The SDK compiler is unavailable on this host or for this revision. Open a separate offline copy in the matching Studio release, run **Verify Controller**, and record its errors, warnings, Studio version and the reviewed artifact hash. |

The Rockwell Python 2.0.2 SDK documents controller builds from Logix Designer revision 37. A component L5X needs its containing project to resolve dependencies. Use the paired ACD for routine-component verification. A build checks the project as compiled and the native readback checks the intended description and surrounding controller XML. Safety-signature authentication, controller execution and engineer sign-off are separate activities.

| Revision tested on Windows | Observed result |
| --- | --- |
| 39.00 | Rockwell wheel 3.0.0 built the ACD containing the reviewed ST routine description with zero diagnostics. The receipt bound the build result to the ACD that Studio reopened. [Acceptance run](agents/handoff.md#2026-11-28--lpm-043--coding-agent-acceptance-on-windows-v39) |
| 38.02 | The SDK built a reviewed ACD, a full L5X documentation copy, and a full L5X containing a private DINT edit. It rejected an incomplete ST expression with `RxSTX_E_UNEXPECTED_TOKEN` and a separate Ladder fixture with `RxCMP_E_AUDIT_OUTPUTS`. Both fixtures had previously opened. |
| 37.00 | The installed checker built a synthetic full project and returned `passed`. |
| 35.00 | The checker returned `manual_required`. The matching Studio desktop opened the synthetic ACD. A manual Verify Controller result is outstanding for that sample. |

## Native snapshot cache measurements

On the Windows 11 build 26200 and SDK wheel 2.0.2 setup above, one MCP session read synthetic revision 38.02 projects through shared selection. The elapsed times include the verified source copy, XML inspection, and MCP response.

| Request | First read | Repeated read |
| --- | ---: | ---: |
| `.ACD` `get_project` | 30.431 s | 0.160 s |
| `.ACD` after replacing the saved bytes with an edited sample | 30.756 s | 0.142 s |
| `.L5K` `get_project` | 34.907 s | 0.137 s |

`get_inventory` on the first cached `.ACD` took 0.367 s. The edited sample produced the new description and fingerprint, and every response matched the saved source hash. The cached exports are bounded to four entries and 128 MiB combined per server process. Larger individual exports are inspected without caching. See the [inspection performance report](performance.md) for workloads with more components and simultaneous clients.

## Failure cases

| Case | Observed outcome |
| --- | --- |
| Rockwell `DayOfWeek.ACD` at revision 26.00, below Rockwell's native support range | The original compatibility run observed the SDK error `SetRSLinxEdition`. Current clients receive a general SDK export failure with revision and installation guidance. |
| Revision 38.02 `.ACD` with the Rockwell Python wheel absent from the MCP environment | `get_project` returned wheel installation guidance. `logix-project-mcp-doctor --project` identified the missing wheel and exited with code 1. |

Both rejected files kept their original hashes. The missing-wheel check ran on a Windows host with Studio 5000 and the SDK service installed.

## Rockwell's SDK requirements

**SDK 3.00.00 with Studio 39.00.** Use the matching Logix Designer installation, the SDK service and the Windows x64 Python wheel supplied by Rockwell. The installed SDK guide lists Python 3.12 through 3.14, .NET 10 and FactoryTalk prerequisites. Starting with Logix Designer v39, FactoryTalk Activation checks the SDK activation's feature version for the project major version. On a default installation the vendor details are in `%PUBLIC%\Documents\Studio 5000\Logix Designer SDK\Documentation\markdown\contents\Licensing.md`. This project's v39 native checks used 64-bit Python 3.12.10. [Install the wheel](../README.md#install) · [Rockwell SDK downloads](https://compatibility.rockwellautomation.com/Pages/Downloads.aspx?c=118&pid=51872)

**SDK 2.02.00.** The following requirements apply to the earlier workstation checks.

Rockwell lists Logix Designer 31 and later for SDK project reads and lists version 38 among the tested releases. SDK 2.02.00 uses Python 3.12 or 3.13 for its Python client. Rockwell lists Windows 10 Pro and Enterprise, Windows 11 Enterprise, and Windows Server 2022 as tested operating systems. [Rockwell SDK 2.02.00 release notes](https://compatibility.rockwellautomation.com/GeneratedReleaseNote.aspx?v1=66601)

The native setup also requires Professional Edition activation or toolkit entitlement, FactoryTalk Linx, FactoryTalk Services Platform, and FactoryTalk Activation 4.04 or later. The SDK Windows service uses matching x86 .NET 10 runtime patches, and the Python client needs a runtime that matches its architecture. See the release notes for the complete requirements and known issues. [Rockwell SDK 2.02.00 release notes](https://compatibility.rockwellautomation.com/GeneratedReleaseNote.aspx?v1=66601)

The full 17.00 `.L5X` sample passed through the server's XML reader in the SDK-free environment. A separate smoke test of an upgraded legacy sample also encountered `SetRSLinxEdition` in both the SDK and MCP. Use the project revision and the published version range to assess support. Rockwell specifies FactoryTalk Linx for SDK communication. [Earlier Windows smoke tests](agents/handoff.md) · [Rockwell SDK 2.02.00 release notes](https://compatibility.rockwellautomation.com/GeneratedReleaseNote.aspx?v1=66601)

## Reproduce the checks

### Prepare a matching sample set

Use the Windows [native setup](../README.md#install) and an empty fixture directory. Run the following from the repository root to generate a synthetic project and both exports. The installed major revision 38 determines the exact Logix Designer patch used for the files.

```powershell
$sdkPython = (Resolve-Path '.venv/Scripts/python.exe').Path
$fixtures = New-Item -ItemType Directory -Path '.local/compatibility' -Force
@'
import asyncio
import sys
from pathlib import Path

from logix_designer_sdk import LogFileEventLogger, LogixProject

async def main():
    acd = Path(sys.argv[1]) / "Synthetic38.ACD"
    with LogFileEventLogger(str(acd.with_suffix(".log"))) as logger:
        with (await LogixProject.create_new_project(str(acd), 38, "1756-L85E", "McpSnapshotSample", logger)) as project:
            await project.save_as(str(acd.with_suffix(".L5K")))
            await project.save_as(str(acd.with_suffix(".L5X")), detailed_l5x=True)

asyncio.run(main())
'@ | & $sdkPython - $fixtures.FullName
```

On a standard Studio 5000 installation with the matching sample packs, the Rockwell samples used here are under `$env:PUBLIC\Documents\Studio 5000\Samples`. Use `DayOfWeek.L5X` in that directory and `ENU\v26\Rockwell Automation\DayOfWeek.ACD` below it.

### Verify native reads

Run the [native MCP smoke test](../BUILD.md#verify-rockwell-sdk-integration-on-windows) once with `Synthetic38.ACD` and once with `Synthetic38.L5K`. It checks two `get_project` calls and the source hash. Use the diagnostic command with `--project` to display the revision for each selected file. [Launch diagnostics](../README.md#check-the-installation)

### Verify SDK-free reads and expected failures

Create a second Python environment with just the MCP package.

```powershell
py -3.12 -m venv .local/compatibility-sdk-free
$sdkFreePython = (Resolve-Path '.local/compatibility-sdk-free/Scripts/python.exe').Path
& $sdkFreePython -m pip install .
& $sdkFreePython -m logix_project_mcp.doctor --project (Join-Path $fixtures.FullName 'Synthetic38.ACD')
```

- Start an [MCP client](../README.md#connect-an-agent) with `$sdkFreePython` for each full `.L5X`. Call `get_project` and controller-scope `list_tags` on both. Use `DayOfWeek.L5X` to call `list_tags` with a program name and `read_routine` with a program and routine from `get_project`. Compare each `source_sha256` with `Get-FileHash -Algorithm SHA256` for that file.
- Use the same SDK-free client with `Synthetic38.ACD` and call `get_project` to check the missing-wheel error. The diagnostic command above should also fail with wheel installation guidance.
- Use the SDK-enabled Python executable with the v26 `DayOfWeek.ACD` and call `get_project` to observe the tool error on an unsupported native revision. Compare `Get-FileHash -Algorithm SHA256` before and after each failure case.

### Verify offline export

Launch the SDK-enabled MCP with a synthetic revision-matched `.ACD` or `.L5K` and add `--export-dir` with an existing scratch directory. Use `get_project` to choose a routine from the sample. Call `export_project` for a full `.L5X`, a full `.L5K`, and a routine `.L5X`, using a new filename each time. Compare each returned `source_sha256` with `Get-FileHash -Algorithm SHA256` for the selected file. Retry with an existing destination and a missing routine, then recheck the selected file, the existing output, and a neighboring file. [Export arguments](mcp-contract.md#offline-export)

In Logix Designer, choose **File > Open** to import a full `.L5X` or `.L5K` and enter a new `.ACD` path when prompted. For a routine export, open a scratch project, select the destination program, and choose the routine option under **File > Import Component**. [Rockwell full-project import](https://www.rockwellautomation.com/en-gb/docs/studio-5000-logix-designer/38-02/contents-ditamap/studio-5000-logix-designer/import-and-export/import-export-a-full-project.html) · [Rockwell component import](https://www.rockwellautomation.com/en-us/docs/studio-5000-logix-designer/38-01/contents-ditamap/studio-5000-logix-designer/import-and-export.html)
