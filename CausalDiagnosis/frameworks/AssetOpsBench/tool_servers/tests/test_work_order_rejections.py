"""The work-order tool reports an HTTP failure without disclosing the service's response body."""

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from servers.wo import main
from servers.wo.couch import CouchClient


@pytest.mark.parametrize("status,body", [
    (403, {"error": "forbidden", "reason": "access denied to https://example.invalid/private_store"}),
    (403, ["unexpected", "array"]),
    (403, "unexpected text"),
    (403, {"error": "forbidden"}),
    (500, {"reason": "private_store"}),
], ids=["forbidden-reason", "array", "string", "no-reason", "server-error"])
async def test_work_order_failure_keeps_the_status_and_omits_the_response_body(monkeypatch, status, body):
    calls = []

    def reject(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(status, json=body)

    url = "https://example.invalid"
    client = CouchClient(url, "private_store")
    await client.aclose()
    async with httpx.AsyncClient(base_url=url, transport=httpx.MockTransport(reject)) as transport:
        monkeypatch.setattr(client, "_c", transport)
        monkeypatch.setattr(main, "_db", client)
        order = {"description": "inspect", "asset_num": "fan", "site_id": "WEST", "wonum": "A1"}
        with pytest.raises(ToolError) as error:
            await main.mcp.call_tool("generate_work_order", order)
    assert calls == [("PUT", "/private_store/wo:WEST:A1")]
    message = str(error.value)
    assert message.endswith(f"database request failed (HTTP {status})")
    assert "example.invalid" not in message and "private_store" not in message
