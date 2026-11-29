"""Request and response schemas exposed by MCP tool discovery."""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import AfterValidator, ConfigDict, Field, with_config

from logix_project_mcp.comparison import ComparisonReport
from logix_project_mcp.export import ExportComponent, validate_filename
from logix_project_mcp.inventory import (
    ProjectInventory,
    RoutineSummary,
    TagSummary,
)
from logix_project_mcp.project import (
    ProjectErrorCode,
    ProjectFormat,
)
from logix_project_mcp.proposals import Operations, Proposal
from logix_project_mcp.routine_edits import RoutineChange
from logix_project_mcp.routines import RoutineInspection
from logix_project_mcp.search import SearchKind, SearchMatch, SymbolKind
from logix_project_mcp.selection import SelectionId, SelectionResult
from logix_project_mcp.tag_edits import TagChange

ToolErrorCode = ProjectErrorCode | Literal["invalid_arguments", "unknown_tool"]
SourceHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
SearchQuery = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]


@with_config(ConfigDict(extra="forbid"))
class ToolArguments(TypedDict):
    pass


class ListTagsArguments(ToolArguments, total=False):
    program: str | None


class ReadRoutineArguments(ToolArguments):
    program: str
    routine: str


class SearchPageArguments(ToolArguments, total=False):
    limit: Annotated[int, Field(ge=1, le=200)]
    offset: Annotated[int, Field(ge=0, le=2_147_483_647)]
    expected_source_sha256: SourceHash | None
    expected_selection_id: SelectionId | None


class SearchArguments(SearchPageArguments):
    query: SearchQuery
    kind: NotRequired[SearchKind]
    program: NotRequired[str | None]


class ReferenceArguments(SearchPageArguments):
    name: SearchQuery
    kind: NotRequired[SymbolKind]
    program: NotRequired[str | None]


class ControllerComparisonScope(ToolArguments):
    kind: Literal["controller"]


class ProgramComparisonScope(ToolArguments):
    kind: Literal["program"]
    program: Annotated[str, Field(min_length=1, pattern=r"\S")]


ComparisonScope = ControllerComparisonScope | ProgramComparisonScope


class CompareArguments(ToolArguments, total=False):
    scope: ComparisonScope | None


class ExportArguments(ToolArguments):
    filename: Annotated[
        str,
        Field(pattern=r'^[^<>:"/\\|?*\x00-\x1f]+[.][lL]5[xXkK]$', max_length=255),
        AfterValidator(validate_filename),
    ]
    component: NotRequired[ExportComponent | None]


class PreviewProposalArguments(ToolArguments):
    expected_source_sha256: SourceHash
    expected_selection_id: NotRequired[SelectionId | None]
    operations: Operations


class ValidateProposalArguments(ToolArguments):
    proposal: Proposal
    expected_approval_id: SourceHash


class TagPreviewArguments(ToolArguments):
    expected_source_sha256: SourceHash
    expected_selection_id: NotRequired[SelectionId | None]
    change: TagChange


class RoutinePreviewArguments(ToolArguments):
    expected_source_sha256: SourceHash
    expected_selection_id: NotRequired[SelectionId | None]
    change: RoutineChange


class DocumentationCopyArguments(ValidateProposalArguments):
    filename: Annotated[
        str,
        Field(pattern=r'^[^<>:"/\\|?*\x00-\x1f]+[.][lL]5[xX]$', max_length=255),
        AfterValidator(validate_filename),
    ]


class VerifyDocumentationArguments(DocumentationCopyArguments):
    expected_artifact_sha256: SourceHash


class ToolErrorDetails(TypedDict):
    code: ToolErrorCode
    message: str


class ProjectIdentity(TypedDict):
    file: str
    format: ProjectFormat


class FormatCapability(TypedDict):
    format: ProjectFormat
    requires_windows: bool
    requires_rockwell_sdk: bool


class Capabilities(SelectionResult):
    schema_version: Literal[1]
    project: ProjectIdentity | None
    formats: list[FormatCapability]
    read_only: bool
    platform: str
    rockwell_sdk_module_found: bool
    comparison_project: NotRequired[ProjectIdentity]
    selection_mode: NotRequired[Literal["shared"]]


class ProgramSummary(TypedDict):
    name: str | None
    routines: list[RoutineSummary]


class SnapshotResult(SelectionResult):
    source_sha256: SourceHash


class ProjectSummary(SnapshotResult, ProjectIdentity):
    controller: str | None
    processor_type: str | None
    software_revision: str | None
    programs: list[ProgramSummary]


class InventoryResult(SnapshotResult, ProjectIdentity, ProjectInventory):
    software_revision: str | None


class TagsResult(SnapshotResult):
    result: list[TagSummary]


class RoutineResult(SnapshotResult):
    result: str
    inspection: RoutineInspection


class SearchResult(SnapshotResult, ProjectIdentity):
    software_revision: str | None
    matches: list[SearchMatch]
    next_offset: int | None


class ComparisonSource(SnapshotResult, ProjectIdentity):
    controller: str | None
    software_revision: str | None


class ComparisonResult(ComparisonReport, SelectionResult):
    before: ComparisonSource
    after: ComparisonSource
