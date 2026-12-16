import httpx
import pytest

from app.elements import ElementsClient, ElementsContractError


@pytest.mark.asyncio
async def test_returns_year_meetings_as_json():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["tenant"] == "test-tenant"
        return httpx.Response(200, json=[{"MO_ID": 1}])

    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://example.test/publikum",
    )
    client = ElementsClient(
        "https://example.test/publikum",
        "test-tenant",
        "test-agent",
        request_delay_seconds=0,
        client=http_client,
    )

    assert await client.get_year_meetings(2027) == [{"MO_ID": 1}]
    await http_client.aclose()


@pytest.mark.asyncio
async def test_rejects_html_error_page():
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text="<html>fallback app page</html>",
            headers={"content-type": "text/html"},
        )

    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="https://example.test/publikum",
    )
    client = ElementsClient(
        "https://example.test/publikum",
        "test-tenant",
        "test-agent",
        request_delay_seconds=0,
        client=http_client,
    )

    with pytest.raises(ElementsContractError, match="HTML"):
        await client.get_meeting(1)
    await http_client.aclose()

