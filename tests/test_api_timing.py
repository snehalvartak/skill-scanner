# Copyright 2026 Cisco Systems, Inc.
# SPDX-License-Identifier: Apache-2.0

"""REST timing is reported separately from the scan duration in the JSON result."""

import io
import logging
import zipfile

from fastapi.testclient import TestClient

from skill_scanner.api import router
from skill_scanner.api.api import app


def test_upload_reports_route_duration_and_worker_timings(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(router, "_API_UPLOAD_ROOT", tmp_path)
    monkeypatch.setattr(router, "_ALLOWED_ROOTS", [tmp_path])
    upload = io.BytesIO()
    with zipfile.ZipFile(upload, "w") as archive:
        archive.writestr("sample/SKILL.md", "---\nname: sample\ndescription: Summarize meeting notes.\n---\n# Notes\n")

    with caplog.at_level(logging.DEBUG, logger=router.logger.name), TestClient(app) as client:
        response = client.post("/scan-upload", files={"file": ("sample.zip", upload.getvalue())})
    assert response.status_code == 200, response.text
    timing = response.headers["server-timing"]
    assert timing.startswith("app;dur=")
    assert float(timing.split("=")[1]) >= response.json()["scan_duration_seconds"] * 1000
    assert "worker wait_ms=" in caplog.text
    assert "setup_ms=" in caplog.text
