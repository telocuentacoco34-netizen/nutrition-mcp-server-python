
import hmac
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from nutrition_tools import (
    search_food_items,
    get_nutrition_by_id,
    calculate_nutrition,
)


# MCP server
mcp = FastMCP(
    "Personal Nutrition & Recipe Data",
    instructions=(
        "Retrieve nutrition facts from USDA FoodData Central. "
        "Search first; when results are ambiguous, ask the user "
        "to choose a food record. Use gram amounts. Missing "
        "nutrient values are unknown, not zero."
    ),
    json_response=True,
    stateless_http=True,
)


@mcp.tool()
def search_food(query: str, limit: int = 8) -> dict[str, Any]:
    """Search USDA FoodData Central and return candidate foods with FDC IDs."""
    return search_food_items(query, limit)


@mcp.tool()
def get_food_nutrition(
    fdc_id: int,
    amount_g: float = 100,
) -> dict[str, Any]:
    """Get nutrition for a selected USDA food record and gram amount."""
    return get_nutrition_by_id(fdc_id, amount_g)


@mcp.tool()
def search_and_calculate_nutrition(
    query: str,
    amount_g: float = 100,
) -> dict[str, Any]:
    """Calculate nutrition only for one exact description match; otherwise return candidates."""
    return calculate_nutrition(query, amount_g)


# Bearer token authentication
class BearerAuthMiddleware:

    def __init__(self, app: ASGIApp, token: str):
        self.app = app
        self.token = token

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers", []))
        supplied = headers.get(
            b"authorization", b""
        ).decode("latin1")

        expected = f"Bearer {self.token}"

        if not hmac.compare_digest(supplied, expected):
            body = b'{"error":"Unauthorized"}'

            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (
                        b"content-length",
                        str(len(body)).encode(),
                    ),
                    (b"www-authenticate", b"Bearer"),
                ],
            })

            await send({
                "type": "http.response.body",
                "body": body,
            })
            return

        await self.app(scope, receive, send)


if __name__ == "__main__":

    if not os.getenv("USDA_API_KEY"):
        raise RuntimeError(
            "USDA_API_KEY is missing in Render environment variables."
        )

    token = os.getenv("MCP_ACCESS_TOKEN", "").strip()

    if len(token) < 24:
        raise RuntimeError(
            "MCP_ACCESS_TOKEN must be at least 24 characters."
        )

    # Render reverse proxy compatibility:
    # Disable MCP DNS rebinding protection.
    # Bearer token authentication remains enabled above.
    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    )

    mcp_app = mcp.streamable_http_app(
        transport_security=transport_security,
    )

    app = BearerAuthMiddleware(
        mcp_app,
        token,
    )

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000")),
        log_level="info",
    )
