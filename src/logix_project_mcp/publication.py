"""Create-only publication of staged files on the destination filesystem."""

import os
from pathlib import Path


def publish_new_file(staged: Path, destination: Path) -> None:
    """Atomically claim the destination name for a verified file.

    The caller cleans up the staging directory, including the staging link left on POSIX.

    Args:
        staged: File in a caller-owned temporary directory on the destination filesystem.
        destination: New name for the published bytes.

    Raises:
        FileExistsError: Another entry already occupies the destination.
        OSError: The filesystem could not publish the file.
    """
    if os.name == "nt":
        os.rename(staged, destination)
    else:
        os.link(staged, destination)
