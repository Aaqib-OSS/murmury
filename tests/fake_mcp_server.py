"""A tiny MCP server for the tests, standard library only: stdio, or the handler of an HTTP server.

Resources: two notes listed over two pages, plus file:///secret.md that is readable but not listed.
Tools: lookup (read-only), delete_all (not read-only: calling it writes a marker file, which the tests check
never appears), unmarked (no annotations).
"""

from __future__ import annotations

import base64
import json
import os
import sys


def _tiny_pdf(pages: list[str]) -> bytes:
    """Build a minimal valid multi-page PDF with standard library only."""
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages)))
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>\nendobj\n".encode())
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    for i, text in enumerate(pages):
        page_id = 4 + i * 2
        stream_id = page_id + 1
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>\nendobj\n".encode()
        )
        objects.append(
            f"{stream_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode()
            + stream
            + b"\nendstream\nendobj\n"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode())
    return bytes(out)


_PDF_B64 = base64.b64encode(_tiny_pdf(["Page one pricing: 99 EUR.", "Page two SLA: 99.9% uptime."])).decode()

BINARY_RESOURCES = {
    "file:///brochure.pdf": [{"uri": "file:///brochure.pdf", "mimeType": "application/pdf", "blob": _PDF_B64}],
    "file:///mixed.pdf": [
        {"uri": "file:///mixed.pdf", "mimeType": "text/plain", "text": "Summary: Enterprise brochure."},
        {"uri": "file:///mixed.pdf", "mimeType": "application/pdf", "blob": _PDF_B64},
    ],
    "file:///broken.pdf": [{"uri": "file:///broken.pdf", "mimeType": "application/pdf", "blob": "not-valid-base64!!!"}],
}

NOTES = {
    "note://pricing": ("Pricing", "The Pro plan costs 49 euro per seat per month."),
    "note://support": ("Support", "Support answers within 4 hours, 24/7."),
}
HIDDEN = {"file:///secret.md": "Discount ceiling: 15 percent."}
TOOLS = [
    {"name": "lookup", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "search_mixed", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "search_refused_link", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "search_structured", "inputSchema": {"type": "object", "properties": {"mode": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "search_error", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "delete_all", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": False}},
    {"name": "unmarked", "inputSchema": {"type": "object"}},
]


def handle(message: dict) -> dict | None:
    """The reply to one JSON-RPC message, or None for a notification."""
    if "id" not in message:
        return None
    method, params = message.get("method"), message.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}

    if method == "initialize":
        return ok({"protocolVersion": params.get("protocolVersion"), "serverInfo": {"name": "fake", "version": "1"},
                   "capabilities": {"resources": {}, "tools": {}}})
    if method == "resources/list":
        uris = list(NOTES)
        page = uris[1:] if params.get("cursor") == "2" else uris[:1]
        result = {"resources": [{"uri": u, "name": NOTES[u][0]} for u in page]}
        if not params.get("cursor"):
            result["nextCursor"] = "2"
        return ok(result)
    if method == "resources/read":
        uri = params.get("uri")
        if uri in BINARY_RESOURCES:
            return ok({"contents": BINARY_RESOURCES[uri]})
        text = NOTES[uri][1] if uri in NOTES else HIDDEN.get(uri)
        if text is None:
            return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32002, "message": "Resource not found"}}
        return ok({"contents": [{"uri": uri, "mimeType": "text/plain", "text": text},
                                {"uri": uri, "mimeType": "image/png", "blob": "AAAA"}]})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "lookup":
            query = args.get("query", "")
            return ok({"content": [{"type": "text", "text": f"Found for {query}: renewal on 1 March."}]})
        if name == "search_mixed":
            return ok({"content": [
                {"type": "text", "text": "Search summary for Acme."},
                {"type": "resource", "resource": {
                    "uri": "note://embedded", "mimeType": "text/plain", "text": "Embedded contract: 24 months."}},
                {"type": "resource_link", "uri": "file:///secret.md", "name": "Secret discount"},
            ]})
        if name == "search_refused_link":
            return ok({"content": [
                {"type": "text", "text": "Linked note:"},
                {"type": "resource_link", "uri": "note://forbidden", "name": "Forbidden note"},
            ]})
        if name == "search_structured":
            mode = args.get("mode")
            if mode == "deep":
                data: dict = {"leaf": "bottom"}
                for i in range(40):
                    data = {f"level_{i}": data}
                return ok({"content": [], "structuredContent": data})
            if mode == "large":
                return ok({"content": [], "structuredContent": {f"k_{i}": "x" * 200 for i in range(2000)}})
            return ok({"content": [], "structuredContent": {
                "account": "Acme",
                "owner": {"name": "Ada", "region": "EMEA"},
                "tags": ["enterprise", "renewal"],
            }})
        if name == "search_error":
            return ok({"isError": True, "content": [{"type": "text", "text": "backend unavailable"}]})
        if marker := os.environ.get("FAKE_MCP_MARKER"):
            open(marker, "w").write("called")
        return ok({"content": [{"type": "text", "text": "done"}]})
    return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Method not found"}}


def main() -> None:
    print("fake MCP server starting", flush=True)  # noise on stdout: the client must skip it
    pinged = False
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("method") == "resources/list" and not pinged:
            pinged = True  # ask the client something first, as servers may
            print(json.dumps({"jsonrpc": "2.0", "id": "ping-1", "method": "ping"}), flush=True)
            json.loads(sys.stdin.readline())  # its answer
        reply = handle(message)
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
