"""
Remote Nutrition MCP server for Claude.ai on Render.
USDA tools are preserved; Open Food Facts tools are added.
Requires MCP Python SDK 1.x: mcp>=1.30,<2
"""
import hmac
import os
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from nutrition_tools import search_food_items, get_nutrition_by_id, calculate_nutrition
from off_tools import (
    search_packaged_food as search_packaged_food_impl,
    get_packaged_food_nutrition as get_packaged_food_nutrition_impl,
)

USDA_API_KEY = os.getenv("USDA_API_KEY", "").strip()
MCP_ACCESS_TOKEN = os.getenv("MCP_ACCESS_TOKEN", "").strip()

if not USDA_API_KEY:
    raise RuntimeError("USDA_API_KEY is missing from Render environment variables.")
if len(MCP_ACCESS_TOKEN) < 24:
    raise RuntimeError("MCP_ACCESS_TOKEN must be at least 24 characters.")

transport_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)

mcp = FastMCP(
    "Personal Nutrition & Recipe Data",
    instructions=(
        "Retrieve nutrition facts from USDA FoodData Central and Open Food Facts. "
        "Use USDA primarily for generic/unpackaged foods and Open Food Facts for "
        "packaged products. Search first; if multiple foods could match, ask the "
        "user to choose. Use gram amounts. Missing nutrient values are unknown, "
        "not zero. Open Food Facts entries are community-contributed and may be "
        "incomplete or inaccurate; always identify the source."
    ),
    json_response=True,
    stateless_http=True,
    transport_security=transport_security,
)

@mcp.tool()
def search_food(query: str, limit: int = 8) -> dict[str, Any]:
    """Search USDA FoodData Central and return candidate foods with FDC IDs."""
    return search_food_items(query=query, limit=limit)

@mcp.tool()
def get_food_nutrition(fdc_id: int, amount_g: float = 100) -> dict[str, Any]:
    """Get nutrition for a selected USDA food record and gram amount."""
    return get_nutrition_by_id(fdc_id=fdc_id, amount_g=amount_g)

@mcp.tool()
def search_and_calculate_nutrition(query: str, amount_g: float = 100) -> dict[str, Any]:
    """Calculate only for a clear exact match; otherwise return candidate foods."""
    return calculate_nutrition(query=query, amount_g=amount_g)

@mcp.tool()
def search_packaged_food(query: str, limit: int = 8, country: str = "en:turkey") -> dict[str, Any]:
    """
    Search packaged foods in Open Food Facts by text.
    Returns product names, brands, barcodes and available nutrition per 100 g/100 ml.
    Search is rate-limited by Open Food Facts; do not call for every keystroke.
    """
    return search_packaged_food_impl(query=query, limit=limit, country=country)

@mcp.tool()
def get_packaged_food_nutrition(barcode: str, amount_g: float = 100) -> dict[str, Any]:
    """
    Retrieve an Open Food Facts product by barcode and scale available per-100-g
    nutrition to the requested gram amount. For liquids, use grams only when the
    product data is per 100 g; do not silently treat ml as grams.
    """
    return get_packaged_food_nutrition_impl(barcode=barcode, amount_g=amount_g)

class BearerAuthMiddleware:
    def __init__(self, app: ASGIApp, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path.startswith("/.well-known/"):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        supplied = headers.get(b"authorization", b"").decode("latin1")
        expected = f"Bearer {self.token}"

        if not hmac.compare_digest(supplied, expected):
            body = b'{"error":"Unauthorized"}'
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            })
            await send({"type": "http.response.body", "body": body})
            return

        await self.app(scope, receive, send)

mcp_http_app = mcp.streamable_http_app()
app = BearerAuthMiddleware(mcp_http_app, MCP_ACCESS_TOKEN)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000")),
        log_level="info",
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
