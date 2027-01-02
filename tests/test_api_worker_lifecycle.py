# Copyright 2026 Cisco Systems, Inc.
# SPDX-License-Identifier: Apache-2.0

"""API worker isolation, lifecycle and upload ownership regressions."""

import asyncio
import io
import threading
import zipfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from anyio import to_thread
from fastapi.testclient import TestClient

from skill_scanner.api import router
from skill_scanner.api.api import app
from skill_scanner.core.models import ScanResult


@pytest.mark.asyncio
async def test_stalled_batch_does_not_take_interactive_worker(monkeypatch, tmp_path):
    (tmp_path / "SKILL.md").write_text("# Notes")
    monkeypatch.setattr(router, "_ALLOWED_ROOTS", [tmp_path])
    monkeypatch.setattr(router, "scan_results_cache", router._BoundedCache())
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    threads = []

    def stalled(*args):
        threads.append(threading.get_ident())
        loop.call_soon_threadsafe(started.set)
        release.wait(timeout=10)

    def scan(path):
        threads.append(threading.get_ident())
        return ScanResult(skill_name="notes", skill_directory=str(path))

    monkeypatch.setattr(router, "MAX_CONCURRENT_BATCHES", 1)
    monkeypatch.setattr(router, "run_batch_scan", stalled)
    monkeypatch.setattr(router, "_build_analyzers", lambda *args, **kwargs: [])
    monkeypatch.setattr(router, "_create_api_scanner", lambda *args: nullcontext(Mock(scan_skill=scan)))
    # One token reproduces exhaustion without launching 40 threads.
    limiter = to_thread.current_default_thread_limiter()
    monkeypatch.setattr(limiter, "total_tokens", 1)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        batches = [
            asyncio.create_task(client.post("/scan-batch", json={"skills_directory": str(tmp_path)})) for _ in range(2)
        ]
        try:
            await asyncio.wait_for(started.wait(), 3)
            response = await asyncio.wait_for(client.post("/scan", json={"skill_directory": str(tmp_path)}), 3)
            assert response.status_code == 200
            assert router._batch_limiter.get().statistics().tasks_waiting == 1
            assert len(threads) == 2  # First batch and interactive scan.
            assert threading.get_ident() not in threads
        finally:
            release.set()
            await asyncio.gather(*batches)
        assert len(threads) == 3


def _archive():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("sample/SKILL.md", "notes")
        archive.writestr("sample/extra.txt", "details")
    return ("sample.zip", data.getvalue())


def test_successful_upload_removes_temporary_files(monkeypatch, tmp_path):
    monkeypatch.setattr(router, "_API_UPLOAD_ROOT", tmp_path)

    async def scan(request, **kwargs):
        assert (Path(request.skill_directory) / "SKILL.md").is_file()
        return {"is_safe": True}

    monkeypatch.setattr(router, "scan_skill", scan)
    response = TestClient(app).post("/scan-upload", files={"file": _archive()})
    assert response.status_code == 200
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("limit", "status"),
    [("MAX_UPLOAD_SIZE_BYTES", 413), ("MAX_ZIP_ENTRIES", 400), ("MAX_ZIP_UNCOMPRESSED_BYTES", 400)],
)
def test_upload_limits_clean_up_rejected_files(monkeypatch, tmp_path, limit, status):
    monkeypatch.setattr(router, "_API_UPLOAD_ROOT", tmp_path)
    monkeypatch.setattr(router, limit, 1)
    response = TestClient(app).post("/scan-upload", files={"file": _archive()})
    assert response.status_code == status
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_cancelled_upload_joins_extraction_before_cleanup(monkeypatch, tmp_path):
    monkeypatch.setattr(router, "_API_UPLOAD_ROOT", tmp_path)
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = threading.Event()
    finished = threading.Event()
    order = []
    original = router._extract_upload
    remove = router.shutil.rmtree
    main_thread = threading.get_ident()

    def extract(file, directory):
        assert threading.get_ident() != main_thread
        loop.call_soon_threadsafe(entered.set)
        release.wait(timeout=5)
        try:
            return original(file, directory)
        finally:
            order.append("extraction stopped")
            finished.set()

    def cleanup(*args, **kwargs):
        assert threading.get_ident() != main_thread
        order.append("cleanup")
        return remove(*args, **kwargs)

    monkeypatch.setattr(router, "_extract_upload", extract)
    monkeypatch.setattr(router.shutil, "rmtree", cleanup)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        upload = asyncio.create_task(client.post("/scan-upload", files={"file": _archive()}))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            upload.cancel()
            loop.call_later(0.1, release.set)
            with pytest.raises(asyncio.CancelledError):
                await upload
        finally:
            release.set()
            await asyncio.to_thread(finished.wait, 3)
    assert order == ["extraction stopped", "cleanup"]
    assert not list(tmp_path.iterdir())
