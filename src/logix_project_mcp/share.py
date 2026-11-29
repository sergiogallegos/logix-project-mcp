"""Share an explicitly selected saved project with a running MCP server."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from logix_project_mcp.project import ProjectReadError, read_project
from logix_project_mcp.selection import (
    SelectionIdentity,
    publish_selection,
    read_selection,
    validate_project_path,
)


class SharedProject(SelectionIdentity):
    source_sha256: str


async def share_project(file: Path, path: Path) -> SharedProject:
    """Verify the saved project before publishing a new shared-selection ID."""
    source = validate_project_path(path)
    snapshot = await read_project(source)
    selection = publish_selection(file, source)
    identity = selection.identity(snapshot)
    assert "selection" in identity  # Publishing a selection always issues an ID.
    return {**identity["selection"], "source_sha256": snapshot.source_sha256}


def main() -> None:
    """Publish a selected or refreshed project and report the result locally."""
    parser = argparse.ArgumentParser(
        description="Share a saved Logix project with the local MCP server."
    )
    parser.add_argument("--selection-file", required=True, type=Path)
    parser.add_argument(
        "--dialog", action="store_true", help="Use Windows dialogs for selection and feedback"
    )
    parser.add_argument(
        "--refresh", action="store_true", help="Share the previously selected path again"
    )
    parser.add_argument(
        "project",
        nargs="?",
        type=Path,
        help="Saved project path, including the Custom Tools argument",
    )
    args = parser.parse_args()
    if args.refresh and args.project is not None:
        parser.error("--refresh uses the previously selected project path")
    if args.project is None and not (args.refresh or args.dialog):
        parser.error("Supply a project path, --refresh, or --dialog")

    root = None
    if args.dialog:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
    try:
        file = args.selection_file.resolve()
        path = args.project
        if args.refresh:
            path = read_selection(file).path
        elif path is None:
            from tkinter import filedialog

            chosen = filedialog.askopenfilename(
                parent=root,
                title="Choose saved Studio 5000 project",
                filetypes=[
                    ("Logix projects", "*.ACD *.L5K *.L5X"),
                ],
            )
            if not chosen:
                return
            path = Path(chosen)
        result = asyncio.run(share_project(file, path))
        if root is not None:
            from tkinter import messagebox

            messagebox.showinfo(
                "Project shared",
                f"{result['path']}\n\nController: {result.get('controller')}\nLogix Designer: {result.get('software_revision')}\n\nThe MCP can now inspect the latest saved project.",
                parent=root,
            )
        else:
            print(json.dumps(result, ensure_ascii=False))
    except (ProjectReadError, OSError, RuntimeError, ValueError) as exc:
        if root is not None:
            from tkinter import messagebox

            messagebox.showerror("Could not share project", str(exc), parent=root)
        else:
            print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
    finally:
        if root is not None:
            root.destroy()


if __name__ == "__main__":
    main()
