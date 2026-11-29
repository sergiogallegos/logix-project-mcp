from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from logix_project_mcp.export import export_saved_project
from logix_project_mcp.project import ProjectReadError, parse_l5x


@pytest.mark.anyio
async def test_destination_created_during_export_wins():
    with TemporaryDirectory() as directory:
        folder = Path(directory)
        source = folder / "Sample.L5X"
        export = folder / "Export.L5X"
        source_data = b"<RSLogix5000Content><Controller /></RSLogix5000Content>"
        source.write_bytes(source_data)

        def create_competing_file(staged: Path):
            export.write_bytes(b"created during the export")
            return parse_l5x(staged)

        with patch("logix_project_mcp.export.parse_l5x", side_effect=create_competing_file):
            with pytest.raises(ProjectReadError) as caught:
                await export_saved_project(source, folder, export.name, None)
        assert caught.value.code == "destination_exists"
        assert export.read_bytes() == b"created during the export"
        assert source.read_bytes() == source_data
        assert set(folder.iterdir()) == {source, export}
