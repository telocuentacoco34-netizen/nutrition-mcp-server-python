
"""
Nutrition MCP Server - Remote HTTP implementation for Claude.ai
"""

import hmac
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from usda_api import USDAApi
from utils import (
    format_nutrition_data,
    format_search_results,
)


# --------------------------------------------------
# Environment configuration
# --------------------------------------------------

API_KEY = os.getenv("USDA_API_KEY", "").strip()
ACCESS_TOKEN = os.getenv("MCP_ACCESS_TOKEN", "").strip()

if not API_KEY:
    raise RuntimeError("USDA_API_KEY is missing.")

if len(ACCESS_TOKEN) < 24:
    raise RuntimeError(
        "MCP_ACCESS_TOKEN must contain at least 24 characters."
    )

api = USDAApi(API_KEY)


# --------------------------------------------------
# MCP server
# --------------------------------------------------

mcp = FastMCP(
    "nutrition-server",
    instructions=(
        "Nutrition lookup server using USDA FoodData Central. "
        "Always use search_food_items first to find matching foods. "
        "When multiple foods are returned, select the correct record "
        "before requesting nutrition information. Do not assume that "
        "different food varieties have identical nutrition values."
    ),
    json_response=True,
    stateless_http=True,
)


@mcp.tool()
async def search_food_items(
    query: str,
    limit: int = 10,
) -> str:
    """Search USDA FoodData Central for food items. Use this first to identify the correct food."""
    try:
        limit = max(1, min(int(limit), 20))
        results = await api.search_food_items(query, limit)
        return format_search_results(results, query)
    except Exception as e:
        return f"Error searching foods: {str(e)}"


@mcp.tool()
async def get_nutrition_by_id(
    fdcId: int,
    amount: str = "100g",
) -> str:
    """Get detailed nutrition information using the FDC ID returned by search_food_items."""
    try:
        nutrition_data = await api.get_nutrition_by_id(
            fdcId,
            amount,
        )
        return format_nutrition_data(nutrition_data)
    except Exception as e:
        return f"Error retrieving nutrition: {str(e)}"


@mcp.tool()
async def search_nutrition(
    ingredient: str,
    amount: str = "100g",
) -> str:
    """Quick nutrition lookup for an ingredient. Prefer search_food_items first when the food may be ambiguous."""
    try:
        nutrition_data = await api.search_nutrition(
            ingredient,
            amount,
        )
        return format_nutrition_data(nutrition_data)
    except Exception as e:
        return f"Error searching nutrition: {str(e)}"


# --------------------------------------------------
# Render host security
# --------------------------------------------------

transport_security = TransportSecuritySettings(
    allowed_hosts=[
        "personal-nutrition-mcp.onrender.com",
        "personal-nutrition-mcp.onrender.com:*",
    ],
)

# Build the Streamable HTTP application.
mcp_app = mcp.streamable_http_app(
    transport_security=transport_security,
)


# --------------------------------------------------
# Bearer token authentication
# --------------------------------------------------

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
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))

        supplied = headers.get(
            b"authorization",
            b"",
        ).decode("latin1")

        expected = f"Bearer {self.token}"

        if not hmac.compare_digest(supplied, expected):
            body = b'{"error":"Unauthorized"}'

            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"www-authenticate", b"Bearer"),
                ],
            })

            await send({
                "type": "http.response.body",
                "body": body,
            })

            return

        await self.app(scope, receive, send)


# --------------------------------------------------
# Application entry point
# --------------------------------------------------

app = BearerAuthMiddleware(
    mcp_app,
    ACCESS_TOKEN,
)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "10000"))

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info",
    )
