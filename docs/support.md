# Working with a saved project

For a first connection, follow the [quick start](../README.md#quick-start). Use a fixed `--project` path to inspect one file. For a workstation with several projects, configure the client and Studio sharing helper with the same absolute `--selection-file` path. The server picks up a successful share on its next request. [Studio menu installation](studio-5000-integration.md#install-send-current-project-to-agent) · [Codex registration](studio-5000-integration.md#connect-codex)

## Check which save you are reading

In the intended Studio window, save your changes and choose **Tools > Send Current Project to Agent**. Call `get_project` and check the returned selection path, controller and software revision. If two windows contain copies with the same controller name, the path distinguishes them. Compare `source_sha256` with `Get-FileHash` on the saved file. Switching focus between windows leaves the last successful selection active. An asterisk in the editor title can explain why a change you see in Studio is missing from a read. [Desktop checks before and after Save](studio-5000-integration.md#observed-desktop-behavior)

## Change a description offline

Choose the output you want before asking the agent for a preview. Each preview is tied to the selected file and its saved bytes.

| Desired result | Starting file and workflow |
| --- | --- |
| A separate ACD and an importable routine L5X | Select the saved ACD and preview one Ladder or Structured Text routine description. The Windows native reviewer stages, reopens and checks both outputs. [Native review](#review-one-routine-in-an-acd) |
| A full L5X with reviewed descriptions | Select a full UTF-8 L5X or export one from a saved ACD or L5K. Follow the steps below. [Full L5X review](#review-descriptions-in-a-full-l5x) |
| A full L5X with a tag or logic change | Select a full UTF-8 L5X. Use the tag reviewer for an eligible private DINT or the routine reviewer for an eligible single literal assignment. [Tag edits](mcp-contract.md#private-dint-tag-edits) · [Ladder and ST edits](mcp-contract.md#offline-routine-edits) |

### Review one routine in an ACD

1. Share the saved ACD. Ask the agent to identify the controller, read the target routine and preview the new description. Have it save the complete `preview_change_proposal` structured response as JSON and give you the `approval_id`. Check the program, routine, current description and replacement.
2. Run the local native reviewer with that JSON, the approval ID and a new output directory under an existing parent. Use the same `--selection-file` or fixed `--project` used for preview. Confirm the diff and output paths at the terminal prompt. Keep the resulting `review_id` separately. [Native review command](mcp-contract.md#reviewed-native-outputs)
3. Run the same reviewer with `--check`, the retained review ID, the original selection and the published directory. Check the build status. If it says `manual_required`, use **Verify Controller** on an offline working copy in the matching Studio version. Open a working copy of the checked `Reviewed.ACD`, or import the checked `Routine.L5X` into a separate offline project. [Studio handoff commands](studio-5000-integration.md#open-a-reviewed-acd-or-import-its-routine)

### Review descriptions in a full L5X

1. Configure the client with an existing `--export-dir` and choose a new filename for each output. For ACD or L5K, use `export_project` to export the full project to L5X, then select that export. For a full UTF-8 L5X, select the file directly.
2. Call `get_project` on the selected L5X. Ask the client to preview a `set_description` operation using that response's source hash and, in shared mode, selection ID. Specify the program for a program tag or routine. Check the scoped target and before/after text. Retain the proposal and its `approval_id`. [Proposal fields and example](mcp-contract.md#offline-change-proposals)
3. Validate the reviewed proposal, create the documentation copy, and verify the copy using the artifact hash returned at creation. Save the exact proposal and creation response objects as JSON. These checks establish which bytes implement the proposal. [Creation and verification arguments](mcp-contract.md#documentation-copy)
4. Run the installed review command from a terminal in the same environment. Supply the original selection file (or the fixed source path used during preview), the two JSON files, and the candidate path. Review the values at the prompt. On approval, retain the returned `review_id` separately and keep the adjacent `.approval.json` with the candidate. [Review command examples](mcp-contract.md#local-review-and-approval)
5. Before opening the copy, run the review command with `--check`, the retained review ID and the same selection or source. In Studio, import the returned `artifact.path` into a separate, unused ACD destination. For a repeatable sample run with readback, use the [acceptance walkthrough](engineer-acceptance.md).

## Recover a native review

After an SDK worker timeout or interruption, check whether the output directory exists. If it is absent and the source and selection still match the preview, rerun the native review with the same proposal, approval ID and destination. Review the diff at the prompt again. If the output directory already exists, check its receipt using the independently retained review ID. If you need another review, choose a new directory.

If review was declined or validation failed before publication, reopen the original saved ACD. The proposal's `preview` identifies the program, routine and requested before/after description. After a new save or a change of selection, generate a fresh preview against the currently selected source, check the diff, then approve into a new directory.

If a published bundle fails `--check`, keep it for comparison and use the original saved project to resume work. For an independent diff, select the original as the baseline, set `--compare-project` to the candidate `Reviewed.ACD`, and call `compare_projects`. Compare the returned source and candidate hashes and the routine's `xml_diff` with the retained receipt and proposal. A replacement bundle requires a fresh local approval. [Project comparison](mcp-contract.md#project-comparison) · [Native review and check](mcp-contract.md#reviewed-native-outputs)

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Client lists no tools, or cannot launch Python | Use the absolute executable path from the environment containing the wheel. Run its doctor against the same sample, then restart the client connection after correcting its configuration. [Client setup](../README.md#connect-an-agent) |
| The L5X doctor passes but the coding client asks for login | Sign in to the client or use an already authenticated client. Start a fresh session with the registered MCP server and repeat the inspection prompt. [Quick start](../README.md#quick-start) |
| `selection_required`, wrong project, or Studio error 786-0 | Open the saved project, share it from the intended window, and confirm the client and helper use the same selection path. A failed share preserves the previous selection. [Share and refresh](studio-5000-integration.md#share-and-refresh) |
| `invalid_project` or `project_unavailable` | For XML, check that you selected a full project export and consult any reported line and column. For an unavailable file, check its current path and read access, wait for Save to finish, then retry. |
| Native reads fail while a full L5X works | Run the environment's doctor with `--project <sample.ACD> --compare-launch-env`. Check the Rockwell wheel in that environment, matching Studio revision, activation, SDK service and .NET runtime. If only the reduced launch fails, forward the working environment values as described in the [installation checks](../README.md#check-the-installation). |
| Studio v39 opens the ACD but the SDK reports a license error | In FactoryTalk Activation Manager, check that the Logix Designer SDK activation covers the project's major version. Follow Rockwell's rehost guidance if the activation needs updating. Retry the doctor with a saved sample. [Version-specific prerequisites](compatibility.md#rockwells-sdk-requirements) |
| `project_changed` or `selection_changed` after preview | Read the current selection again. A refresh changes its ID even when the bytes match. Generate and review a fresh proposal using the new identity. |
| `destination_exists` or `artifact_changed` | For an occupied destination, use an unused filename. For a changed candidate, return to the saved source, create and verify a new copy, then repeat local review. Keep the previous review record with its original artifact. |
| Studio rejects the import destination with 716-80042029 | In the revision 38.02 sample run Studio rejected `Studio inspection.ACD` and accepted `McpReviewed.ACD`. Try an unused simple project name in a writable scratch directory. If access is denied when opening the reviewed L5X, check the account that staged it and the account running Studio. [Desktop handoff](studio-5000-integration.md#open-a-reviewed-full-l5x-documentation-copy) |

For a support report, include the package and Python versions, host OS, selected format and software revision, tool or command, exact error code, and the doctor checks that passed or failed. For native failures, include the Studio and SDK versions and whether the inherited and reduced launches differed. Use a synthetic or Rockwell sample to reproduce the issue and redact private paths and project details. [Tool error reference](mcp-contract.md#tool-errors)
