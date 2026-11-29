"""Load a saved project into the XML representation used by the MCP tools."""

import asyncio
import os
import stat
import sys
from collections import OrderedDict
from collections.abc import Coroutine
from contextlib import suppress
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, BinaryIO, Literal, NamedTuple, get_args
from xml.etree.ElementTree import Element, ParseError

from anyio import CancelScope
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from logix_project_mcp._sdk_worker import WorkerFailure

ProjectFormat = Literal["acd", "l5k", "l5x"]
PROJECT_EXTENSIONS = {f".{format_name}" for format_name in get_args(ProjectFormat)}
SDK_TIMEOUT_SECONDS = 90
COPY_CHUNK_SIZE = 1024 * 1024

ProjectErrorCode = Literal[
    "project_unavailable",
    "project_changed",
    "invalid_project",
    "unsupported_platform",
    "sdk_timeout",
    "sdk_error",
    "not_found",
    "destination_exists",
    "export_failed",
    "selection_required",
    "invalid_selection",
    "selection_changed",
    "ambiguous_target",
    "invalid_proposal",
    "artifact_changed",
    "artifact_unavailable",
    "unsupported_safety_content",
]


class ProjectReadError(Exception):
    """An expected saved-project failure with a message for the MCP client."""

    def __init__(self, code: ProjectErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ProjectErrorCode = code


class ProjectSnapshot(NamedTuple):
    """A parsed full export and the SHA-256 of the saved source used to produce it."""

    root: Element
    controller: Element
    source_sha256: str


class SourceChanged(Exception):
    """The selected file changed while a snapshot was being copied."""


class NativeSnapshotCache:
    """Bounded, session-local cache of validated, immutable native export bytes."""

    def __init__(self, max_bytes: int = 128 * 1024 * 1024, max_entries: int = 4) -> None:
        self.max_bytes = max_bytes
        self.max_entries = max_entries
        self._entries: OrderedDict[tuple[Path, str], bytes] = OrderedDict()
        self._size = 0

    def get(self, key: tuple[Path, str]) -> bytes | None:
        """Return cached export bytes and mark a hit as recently used."""
        value = self._entries.get(key)
        if value is not None:
            self._entries.move_to_end(key)
        return value

    def put(self, key: tuple[Path, str], value: bytes) -> None:
        """Cache an export, evicting older entries to satisfy both capacity limits."""
        if len(value) > self.max_bytes or self.max_entries < 1:
            return
        previous = self._entries.pop(key, None)
        if previous is not None:
            self._size -= len(previous)
        while self._entries and (
            self._size + len(value) > self.max_bytes or len(self._entries) >= self.max_entries
        ):
            _, evicted = self._entries.popitem(last=False)
            self._size -= len(evicted)
        self._entries[key] = value
        self._size += len(value)


async def read_project(path: Path, cache: NativeSnapshotCache | None = None) -> ProjectSnapshot:
    """Read a verified snapshot of the selected saved project.

    Args:
        path: Saved full L5X export or native ACD or L5K project.
        cache: Optional session cache of validated native exports, keyed by path and digest.

    Returns:
        A freshly parsed tree, its controller, and the digest of the original saved bytes.

    Raises:
        ProjectReadError: The source changed, the export was invalid, or native conversion failed.
    """
    native = path.suffix.lower() != ".l5x"
    if native and sys.platform != "win32":
        raise ProjectReadError(
            "unsupported_platform", "ACD and L5K inspection requires the Rockwell SDK on Windows."
        )

    cache_key = None
    export_bytes = None
    try:
        with TemporaryDirectory(prefix="logix-project-mcp-") as directory:
            snapshot = Path(directory) / f"source{path.suffix}"
            fingerprint = await snapshot_source(path, snapshot)
            if native and cache is not None:
                key = (path, fingerprint)
                export_bytes = cache.get(key)
                if export_bytes is None:
                    cache_key = key
            if export_bytes is not None:
                root = await finish_file_operation(asyncio.to_thread(parse_l5x_bytes, export_bytes))
            elif native:
                xml = Path(directory) / "snapshot.L5X"
                await export_snapshot(snapshot, xml, path.name)
                if cache is not None and xml.stat().st_size <= cache.max_bytes:
                    export_bytes = await finish_file_operation(asyncio.to_thread(xml.read_bytes))
                    root = await finish_file_operation(
                        asyncio.to_thread(parse_l5x_bytes, export_bytes)
                    )
                else:
                    root = await finish_file_operation(asyncio.to_thread(parse_l5x, xml))
            else:
                root = await finish_file_operation(asyncio.to_thread(parse_l5x, snapshot))
    except OSError as exc:
        raise ProjectReadError(
            "project_unavailable", "Could not create or read the temporary project snapshot."
        ) from exc

    controller = controller_from_l5x(root)
    if cache is not None and cache_key is not None and export_bytes is not None:
        cache.put(cache_key, export_bytes)
    return ProjectSnapshot(root, controller, fingerprint)


def controller_from_l5x(root: Element) -> Element:
    """Return the controller element after verifying that the export represents a full project."""
    controller = root.find("Controller")
    if root.tag != "RSLogix5000Content" or controller is None:
        raise ProjectReadError(
            "invalid_project", "Expected a Logix Designer project with a controller."
        )
    if root.get("TargetType", "Controller") != "Controller":
        raise ProjectReadError(
            "invalid_project", "Select a full project export to inspect its controller."
        )
    return controller


async def snapshot_source(path: Path, snapshot: Path) -> str:
    """Copy a saved file and translate access or consistency failures into project errors."""
    try:
        return await finish_file_operation(asyncio.to_thread(copy_snapshot, path, snapshot))
    except SourceChanged as exc:
        raise ProjectReadError(
            "project_changed",
            f"{path.name} changed while it was being copied. Retry after the save completes.",
        ) from exc
    except OSError as exc:
        raise ProjectReadError(
            "project_unavailable", f"Could not read {path.name}. Check file access and retry."
        ) from exc


async def finish_file_operation[T](operation: Coroutine[Any, Any, T]) -> T:
    # The thread may still hold an open file when the caller is cancelled.
    """Wait for file work to finish before cancellation can remove its temporary directory."""
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        with CancelScope(shield=True), suppress(Exception):
            await task
        raise


def file_version(info: os.stat_result) -> tuple[int, int, int, int]:
    """Return the device, inode, byte length, and modification time used to detect saves."""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def hash_source(source: BinaryIO, size: int, destination: BinaryIO | None = None) -> str:
    """Hash exactly size bytes, optionally copying them, and raise SourceChanged on early EOF."""
    digest = sha256()
    remaining = size
    while remaining:
        chunk = source.read(min(remaining, COPY_CHUNK_SIZE))
        if not chunk:
            raise SourceChanged
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
        remaining -= len(chunk)
    return digest.hexdigest()


def copy_snapshot(path: Path, snapshot: Path) -> str:
    """Copy a regular file while checking its identity and contents across the read.

    Args:
        path: Source directory entry selected by the engineer.
        snapshot: New file to create inside the caller's staging directory.

    Returns:
        The SHA-256 of the copied bytes.

    Raises:
        SourceChanged: The directory entry, file metadata, or bytes changed during copying.
        ProjectReadError: The selected entry is not a regular file.
        OSError: An input or output file could not be accessed.
    """
    expected = path.lstat()
    if not stat.S_ISREG(expected.st_mode):
        raise ProjectReadError(
            "project_unavailable", f"{path.name} is no longer a regular saved project file."
        )
    version = file_version(expected)
    with path.open("rb", buffering=0) as source:
        if file_version(os.fstat(source.fileno())) != version:
            raise SourceChanged
        with snapshot.open("xb") as destination:
            fingerprint = hash_source(source, expected.st_size, destination)
        source.seek(0)
        # A Windows writer can change bytes before the last-write time is updated.
        if hash_source(source, expected.st_size) != fingerprint:
            raise SourceChanged
        if file_version(os.fstat(source.fileno())) != version:
            raise SourceChanged
    if file_version(path.lstat()) != version:
        raise SourceChanged
    return fingerprint


def parse_l5x(source: Path | BinaryIO) -> Element:
    """Parse a saved export with DTDs prohibited and translate XML errors for the client."""
    try:
        root = ElementTree.parse(source, forbid_dtd=True).getroot()
        if root is None:
            raise ProjectReadError("invalid_project", "Expected a Logix Designer XML document.")
        return root
    except DefusedXmlException as exc:
        raise ProjectReadError(
            "invalid_project", "The saved XML contains a prohibited XML declaration."
        ) from exc
    except ParseError as exc:
        line, column = exc.position
        raise ProjectReadError(
            "invalid_project", f"Malformed XML at line {line}, column {column}."
        ) from exc
    except (LookupError, ValueError) as exc:
        raise ProjectReadError(
            "invalid_project", "The saved XML uses an unsupported encoding."
        ) from exc


def parse_l5x_bytes(data: bytes) -> Element:
    """Parse an in-memory export with the same restrictions as an on-disk file."""
    return parse_l5x(BytesIO(data))


async def export_snapshot(
    snapshot: Path, output: Path, source_name: str, component_xpath: str | None = None
) -> None:
    """Export a staged project or one component using the isolated SDK worker."""
    selector = (component_xpath,) if component_xpath is not None else ()
    await run_sdk_worker(source_name, "export", str(snapshot), str(output), *selector)


async def run_sdk_worker(source_name: str, action: str, *arguments: str) -> None:
    """Run a bounded SDK operation and reap the child before releasing its staging files."""
    timeout = 300 if action == "build" else SDK_TIMEOUT_SECONDS
    process = None
    with CancelScope(shield=True):
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "logix_project_mcp._sdk_worker",
            *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    if process is None:
        raise asyncio.CancelledError
    try:
        async with asyncio.timeout(timeout):
            await process.wait()
    except TimeoutError as exc:
        raise ProjectReadError(
            "sdk_timeout",
            f"Logix Designer SDK did not finish {action}ing {source_name} within {timeout} seconds.",
        ) from exc
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            with CancelScope(shield=True):
                await process.wait()

    if process.returncode:
        hints: dict[int, str] = {
            WorkerFailure.SDK_IMPORT: "Check that Rockwell's Python wheel is installed in the server environment.",
            WorkerFailure.RUNTIME_LOAD: "Check the .NET runtime and DOTNET_ROOT in the MCP client configuration.",
            WorkerFailure.EXPORT: "Check the project revision and SDK installation with logix-project-mcp-doctor.",
        }
        hint = hints.get(
            process.returncode,
            f"The SDK worker exited unexpectedly with code {process.returncode}. Retry the request.",
        )
        raise ProjectReadError(
            "sdk_error", f"Logix Designer SDK could not {action} {source_name}. {hint}"
        )
