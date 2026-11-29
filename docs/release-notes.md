# 1.0.0 release notes

Version 1.0.0 supports saved-project inspection, comparison, exports and reviewed offline edits. A full L5X works with Python alone. ACD and L5K workflows use the licensed Windows SDK and a matching Studio installation. The acceptance results below identify the development artifacts that established those workflows. [Supported formats and revisions](compatibility.md) · [Operator guide](support.md)

## November 28 acceptance build

The Windows acceptance run installed the 0.1.0 wheel built from the working checkout with SHA-256 `38b3d14c74862e50b5e7ddaf1d25a3f87184e03bdb2d9d2ca87e34518aba181f`. Use this fingerprint to identify the locally tested artifact. The earlier hosted wheel below has the same package version. [Acceptance evidence](agents/handoff.md#2026-11-28--lpm-043--coding-agent-acceptance-on-windows-v39)

| Workflow | Verified behavior |
| --- | --- |
| Ask an agent about a saved rung | From one prompt, Codex CLI 0.172.0 located the controller tag `SampleReady` and verified its exact rung using three MCP calls in an SDK-free installation. [Repeat the quick start](../README.md#quick-start) |
| Review a native ACD | On Studio 39.00 with Rockwell wheel 3.0.0, the local reviewer applied one ST routine description to a copy of a synthetic 1756-L85E project. The SDK built the copy with zero diagnostics. Studio reopened it and the source hash stayed intact. [Review and reopen](studio-5000-integration.md#open-a-reviewed-acd-or-import-its-routine) |
| Recover a review | Refreshing the shared selection invalidated the old proposal. An interrupted import left the source intact and the destination available for a retry. The local reviewer can recheck the published ACD, routine L5X and approval record against the retained review ID. [Recovery evidence](agents/handoff.md#2026-11-28--lpm-040--done--codex-on-main) |
| Review from L5K or full L5X | The v39 L5K run exported a full L5X before review. The SDK-free run started with a full L5X. Both verified the description change and read back the saved routine sections. [Format and revision matrix](compatibility.md#verified-reads) |

The Studio **Tools > Send Current Project to Agent** menu and its behavior with unsaved edits were exercised on 38.02. The v39 run shared an open ACD through the installed helper and verified desktop reopen. [Saved versus unsaved checks](studio-5000-integration.md#observed-desktop-behavior) · [v39 acceptance](agents/handoff.md#2026-11-28--lpm-043--coding-agent-acceptance-on-windows-v39)

## Changes since the verified baseline

Development builds containing `preview_routine_edit` also support uncalled, single-assignment Ladder and Structured Text routines. Updates change one literal while preserving the destination and comments. [Routine review procedure](mcp-contract.md#offline-routine-edits)

Development builds containing `preview_tag_edit` support reviewed create, value update, rename and removal for private decimal DINT tags in a full UTF-8 L5X. Use the local `logix-project-mcp-review-tag` command from the same build. [Supported tags and review procedure](mcp-contract.md#private-dint-tag-edits)

## Baseline for the documentation walkthrough

The verified baseline is commit `532d8df` from November 25, 2026. Development builds share package version `0.1.0`. Identify a tested build by its commit, CI run and wheel SHA-256. The wheel from the run below has SHA-256 `a4756d703c4a121246a7ef0100aa5a98853271c101db2490fb378ca6022ad4b0`. [Source at that commit](https://github.com/sergiogallegos/logix-project-mcp/tree/532d8df) · [CI run and wheel](https://github.com/sergiogallegos/logix-project-mcp/actions/runs/45673077213)

| Workflow | Verification evidence |
| --- | --- |
| Install and inspect | The wheel passed SDK-free CI on Windows and Ubuntu with Python 3.12 and 3.13. Windows native reads were exercised on specific ACD and L5K revisions. Full L5X reads include the revision 17.00 Rockwell sample. [Format and revision matrix](compatibility.md#verified-reads) |
| Share from Studio | In Logix Designer 38.02 the Tools menu supplied the path from the invoking window. An unsaved description edit became visible after Save. An explicit refresh creates a new selection ID. [Desktop observations](studio-5000-integration.md#observed-desktop-behavior) · [Menu verification](studio-5000-integration.md#menu-verification) |
| Inspect, compare and export | Stdio tools expose saved inventory, scoped search and routine source, compare two selected projects and export to new files. The revision 38.02 export checks include SDK reopen and component import. [Tool contract](mcp-contract.md) · [Export evidence](compatibility.md#verified-exports) |
| Review offline documentation | A synthetic revision 38.02 ACD was shared, exported to a full L5X, and given a reviewed ST routine description. Studio imported the checked L5X into a new ACD. MCP readback confirmed the description and preserved routine sections. L5K and SDK-free L5X inputs also passed the full-L5X review path. [Acceptance evidence and environment](agents/handoff.md#2026-11-25--lpm-043--in-progress--codex-on-main) |

The published wheel was verified on Windows and Ubuntu. The release includes a 30-second Codex CLI demo. [GitHub release](https://github.com/sergiogallegos/logix-project-mcp/releases/tag/v1.0.0)
