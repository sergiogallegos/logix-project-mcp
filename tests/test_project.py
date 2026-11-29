import asyncio
import os
import sys
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from anyio import CancelScope

from logix_project_mcp import project as reader

PROJECT = b'<RSLogix5000Content><Controller Name="First" /></RSLogix5000Content>'
UPDATED = PROJECT.replace(b"First", b"Later")


@pytest.mark.anyio
class TestProject:
    @pytest.fixture(autouse=True)
    def setup_project(self, tmp_path):
        self.source = tmp_path / "Selected.L5X"
        self.source.write_bytes(PROJECT)

    async def test_rejects_changed_bytes_even_with_same_size_and_mtime(self):
        original = self.source.stat()
        hash_source = reader.hash_source

        def change_after_copy(source, size, destination=None):
            digest = hash_source(source, size, destination)
            if destination is not None:
                self.source.write_bytes(UPDATED)
                os.utime(self.source, ns=(original.st_atime_ns, original.st_mtime_ns))
            return digest

        with patch.object(reader, "hash_source", side_effect=change_after_copy):
            with pytest.raises(
                reader.ProjectReadError, match="changed while it was being copied"
            ) as failure:
                await reader.read_project(self.source)
        assert failure.value.code == "project_changed"

        assert self.source.stat().st_mtime_ns == original.st_mtime_ns
        result = await reader.read_project(self.source)
        assert result.controller.get("Name") == "Later"
        assert result.source_sha256 == sha256(UPDATED).hexdigest()
        assert self.source.read_bytes() == UPDATED

    async def test_cancelled_copy_finishes_before_snapshot_directory_is_removed(self):
        started = asyncio.Event()
        release = Event()
        loop = asyncio.get_running_loop()
        snapshots = []
        copy = reader.copy_snapshot

        def held_copy(path, snapshot):
            snapshots.append(snapshot.parent)
            loop.call_soon_threadsafe(started.set)
            if not release.wait(5):
                raise RuntimeError("test did not release the copy")
            return copy(path, snapshot)

        with patch.object(reader, "copy_snapshot", side_effect=held_copy):
            task = asyncio.create_task(reader.read_project(self.source))
            try:
                await asyncio.wait_for(started.wait(), 5)
                task.cancel()
                await asyncio.sleep(0)
                assert snapshots[0].is_dir()
                assert not task.done()
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await task

        assert not snapshots[0].exists()
        assert (await reader.read_project(self.source)).source_sha256 == (
            sha256(PROJECT).hexdigest()
        )


@pytest.mark.anyio
class TestWorker:
    @pytest.fixture(autouse=True)
    async def setup_project(self, tmp_path, patch_stack):
        self.source = tmp_path / "Selected.ACD"
        self.source.write_bytes(PROJECT)
        self.processes = []
        self.snapshots = []
        self.on_launch = None
        self.script = "import time; time.sleep(30)"
        spawn = asyncio.create_subprocess_exec

        async def fake_worker(executable, module_flag, module, snapshot, output, **kwargs):
            self.snapshots.append(Path(snapshot))
            assert Path(snapshot) != self.source
            process = await spawn(executable, "-c", self.script, snapshot, output, **kwargs)
            self.processes.append(process)
            if self.on_launch is not None:
                self.on_launch()
            return process

        patch_stack.enter_context(
            patch.object(
                reader, "sys", SimpleNamespace(platform="win32", executable=sys.executable)
            )
        )
        patch_stack.enter_context(
            patch.object(reader.asyncio, "create_subprocess_exec", side_effect=fake_worker)
        )

        yield
        for process in self.processes:
            if process.returncode is None:
                process.kill()
                await process.wait()

    async def check_recovery(self):
        assert len(self.processes) == 1
        assert self.processes[0].returncode is not None
        assert not self.snapshots[0].parent.exists()
        self.on_launch = None
        self.script = "import shutil, sys; shutil.copyfile(sys.argv[1], sys.argv[2])"

        result = await reader.read_project(self.source)
        assert result.controller.get("Name") == "First"
        assert result.source_sha256 == sha256(PROJECT).hexdigest()
        assert self.source.read_bytes() == PROJECT
        assert self.snapshots[0] != self.snapshots[1]
        assert not self.snapshots[1].parent.exists()

    async def test_timeout_reaps_stalled_worker_and_next_read_succeeds(self):
        with patch.object(reader, "SDK_TIMEOUT_SECONDS", 0.2):
            with pytest.raises(
                reader.ProjectReadError, match="did not finish exporting Selected.ACD"
            ) as failure:
                await reader.read_project(self.source)
        assert failure.value.code == "sdk_timeout"
        await self.check_recovery()

    async def test_worker_failure_reports_status_and_recovers(self, subtests):
        for code, hint in (
            (20, "Python wheel"),
            (21, "DOTNET_ROOT"),
            (22, "project revision"),
            (7, "code 7"),
        ):
            with subtests.test(code=code):
                self.script = f"import sys; print('private diagnostic marker', file=sys.stderr); sys.exit({code})"
                with pytest.raises(reader.ProjectReadError) as error:
                    await reader.read_project(self.source)
                assert error.value.code == "sdk_error"
                assert hint in str(error.value)
                assert "private diagnostic marker" not in str(error.value)
                assert not self.snapshots[-1].parent.exists()
        self.script = "import shutil, sys; shutil.copyfile(sys.argv[1], sys.argv[2])"
        assert (await reader.read_project(self.source)).source_sha256 == (
            sha256(PROJECT).hexdigest()
        )

    async def test_mcp_style_cancellation_reaps_worker_and_next_read_succeeds(self):
        with CancelScope() as request:
            self.on_launch = lambda: asyncio.get_running_loop().call_soon(request.cancel)
            await reader.read_project(self.source)
        assert request.cancelled_caught
        await self.check_recovery()

    async def test_cancellation_during_worker_launch_reaps_worker(self):
        with CancelScope() as request:
            self.on_launch = request.cancel
            await reader.read_project(self.source)
        assert request.cancelled_caught
        await self.check_recovery()

    async def test_cache_reuses_only_verified_saved_bytes(self):
        self.script = "import shutil, sys; shutil.copyfile(sys.argv[1], sys.argv[2])"
        cache = reader.NativeSnapshotCache()
        first = await reader.read_project(self.source, cache)
        first.controller.set("Name", "Mutated in memory")
        second = await reader.read_project(self.source, cache)
        assert second.controller.get("Name") == "First"
        assert len(self.processes) == 1

        old = self.source.stat()
        self.source.write_bytes(UPDATED)
        os.utime(self.source, ns=(old.st_atime_ns, old.st_mtime_ns))
        saved = await reader.read_project(self.source, cache)
        assert saved.controller.get("Name") == "Later"
        assert saved.source_sha256 == sha256(UPDATED).hexdigest()
        assert len(self.processes) == 2
        assert self.source.read_bytes() == UPDATED

        other = self.source.with_name("Other.ACD")
        other.write_bytes(UPDATED)
        await reader.read_project(other, cache)
        assert len(self.processes) == 3
        self.source.unlink()
        with pytest.raises(reader.ProjectReadError) as failure:
            await reader.read_project(self.source, cache)
        assert failure.value.code == "project_unavailable"
        assert len(self.processes) == 3

    async def test_invalid_exports_are_not_cached_and_cache_is_bounded(self):
        cache = reader.NativeSnapshotCache(max_entries=2, max_bytes=len(PROJECT) * 2)
        self.script = "import pathlib,sys; pathlib.Path(sys.argv[2]).write_text('<invalid/>')"
        with pytest.raises(reader.ProjectReadError):
            await reader.read_project(self.source, cache)

        self.script = "import shutil, sys; shutil.copyfile(sys.argv[1], sys.argv[2])"
        await reader.read_project(self.source, cache)
        assert len(self.processes) == 2
        for name in ("Second.ACD", "Third.ACD"):
            other = self.source.with_name(name)
            other.write_bytes(PROJECT)
            await reader.read_project(other, cache)
        await reader.read_project(self.source, cache)
        assert len(self.processes) == 5

        tiny = reader.NativeSnapshotCache(max_bytes=1)
        await reader.read_project(self.source, tiny)
        await reader.read_project(self.source, tiny)
        assert len(self.processes) == 7

    async def test_failed_worker_does_not_publish_cache_entry(self):
        cache = reader.NativeSnapshotCache()
        self.script = "import sys; sys.exit(2)"
        with pytest.raises(reader.ProjectReadError) as failure:
            await reader.read_project(self.source, cache)
        assert failure.value.code == "sdk_error"
        self.script = "import shutil, sys; shutil.copyfile(sys.argv[1], sys.argv[2])"
        await reader.read_project(self.source, cache)
        await reader.read_project(self.source, cache)
        assert len(self.processes) == 2
