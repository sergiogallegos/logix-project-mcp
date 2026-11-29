"""Shared fixtures for offline tests and local MCP subprocesses."""

from collections.abc import Iterator
from contextlib import ExitStack

import pytest


@pytest.fixture
def anyio_backend() -> str:
    """Run asynchronous tests on the same asyncio backend as the server."""
    return "asyncio"


@pytest.fixture
def patch_stack() -> Iterator[ExitStack]:
    """Unwind worker and SDK stand-ins even if fixture setup fails."""
    with ExitStack() as stack:
        yield stack
