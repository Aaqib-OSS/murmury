"""Tests for reading binary MCP resources (PDF, Word, Excel, etc.)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from copilot import material
from copilot.connectors import mcp as mcp_connector
from copilot.mcp_client import Client, StdioTransport


SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


def _server(resources: list[str], *, list_resources: bool = False) -> mcp_connector.McpServer:
    return mcp_connector.McpServer(
        "docs",
        {
            "command": sys.executable,
            "args": [SERVER],
            "resources": resources,
            "list_resources": list_resources,
        },
    )


def test_suffix_for_mime_maps_supported_types():
    assert material.suffix_for_mime("application/pdf") == ".pdf"
    assert material.suffix_for_mime("application/pdf; charset=utf-8") == ".pdf"
    assert material.suffix_for_mime("text/csv") == ".csv"
    assert material.suffix_for_mime(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ) == ".docx"
    assert material.suffix_for_mime(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ) == ".xlsx"
    assert material.suffix_for_mime("image/png") is None
    assert material.suffix_for_mime("") is None
    assert material.suffix_for_mime(None) is None


def test_load_bytes_cleans_up_temp_files(monkeypatch):
    created: list[Path] = []
    real_tempdir = tempfile.TemporaryDirectory

    class TrackingTempDir(real_tempdir):
        def __enter__(self):
            path = super().__enter__()
            created.append(Path(path))
            return path

    monkeypatch.setattr(tempfile, "TemporaryDirectory", TrackingTempDir)
    text, warning = material.load_bytes(b"col1,col2\n1,2\n", "text/csv", "data.csv")
    assert warning is None
    assert "col1" in text
    assert created and not created[0].exists()


def test_client_read_resource_parts_returns_text_and_binary():
    transport = StdioTransport(sys.executable, [SERVER])
    with Client(transport, timeout=10) as client:
        parts = client.read_resource_parts("file:///mixed.pdf")
    assert len(parts) == 2
    assert parts[0]["text"] == "Summary: Enterprise brochure."
    assert parts[1]["mimeType"] == "application/pdf"
    assert isinstance(parts[1]["blob"], str)


def test_mcp_fetch_pdf_preserves_page_numbers():
    sources = _server(["file:///brochure.pdf"]).fetch({})
    assert len(sources) == 1
    assert sources[0].warning is None
    assert "[page 1]" in sources[0].text
    assert "[page 2]" in sources[0].text
    assert "99 EUR" in sources[0].text


def test_mcp_fetch_mixed_resource_keeps_text_and_binary():
    sources = _server(["file:///mixed.pdf"]).fetch({})
    assert len(sources) == 1
    assert sources[0].name == "docs: mixed.pdf"
    assert "Enterprise brochure." in sources[0].text
    assert "[page 1]" in sources[0].text
    assert "99.9% uptime" in sources[0].text


def test_mcp_fetch_broken_base64_warns_without_crashing():
    sources = _server(["file:///broken.pdf"]).fetch({})
    assert any(s.warning and "invalid base64" in s.warning for s in sources)


def test_mcp_fetch_unsupported_binary_warns_with_mime_type():
    sources = _server(["note://pricing"]).fetch({})
    assert any("49 euro" in s.text for s in sources)
    assert any(s.warning and "unsupported type image/png" in s.warning for s in sources)


def test_mcp_fetch_respects_max_chars_for_binary(monkeypatch):
    monkeypatch.setattr(mcp_connector, "MAX_CHARS", 25)
    sources = _server(["file:///brochure.pdf"]).fetch({})
    assert len(sources) == 1
    assert len(sources[0].text) == 25
    assert sources[0].warning and "cut at 25 characters" in sources[0].warning
