"""
Open Food Facts read-only integration for packaged foods.

Text search currently uses the legacy full-text search endpoint because the
current v3 API does not expose general full-text search. Barcode lookups use v3.
Read-only requests require a descriptive User-Agent and must respect OFF limits.
"""
import os
import re
from typing import Any, Optional

import requests

OFF_BASE = "https://world.openfoodfacts.org"
OFF_USER_AGENT = os.getenv(
    "OFF_USER_AGENT",
    "PersonalNutritionRecipeCoach/0.2 (contact: configure OFF_USER_AGENT in Render)",
)
TIMEOUT_SECONDS = 20

FIELDS = ",".join([
    "code", "product_name", "product_name_en", "brands", "quantity",
    "ingredients_text", "ingredients_text_en", "allergens", "allergens_tags",
    "nutriments", "nutrition_data_per", "nutrition_data_prepared_per",
    "countries_tags", "categories_tags", "completeness", "last_modified_t",
])

def _headers() -> dict[str, str]:
    return {
        "User-Agent": OFF_USER_AGENT,
        "Accept": "application/json",
    }

def _request(url: str, params: Optional[dict] = None) -> dict[str, Any]:
    try:
        response = requests.get(
            url,
            params=params,
            headers=_headers(),
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Unexpected Open Food Facts response format.")
        return data
    except requests.Timeout as exc:
        raise RuntimeError("Open Food Facts request timed out. Try again later.") from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        if status == 429:
            raise RuntimeError(
                "Open Food Facts rate limit reached. Wait before making another request."
            ) from exc
        raise RuntimeError(f"Open Food Facts returned HTTP {status}.") from exc
    except requests.RequestException as exc:
        raise RuntimeError(f"Open Food Facts connection error: {exc.__class__.__name__}.") from exc
    except ValueError as exc:
        raise RuntimeError("Open Food Facts returned invalid JSON.") from exc

def _clean_product(product: dict[str, Any]) -> dict[str, Any]:
    nutriments = product.get("nutriments") or {}
    # Values are intentionally returned per the database's stated basis.
    # OFF keys ending in _100g / _100ml are not interchangeable.
    nutrition = {
        "energy_kcal_per_100g": _number(nutriments.get("energy-kcal_100g")),
        "energy_kj_per_100g": _number(nutriments.get("energy-kj_100g")),
        "protein_g_per_100g": _number(nutriments.get("proteins_100g")),
        "carbohydrate_g_per_100g": _number(nutriments.get("carbohydrates_100g")),
        "sugars_g_per_100g": _number(nutriments.get("sugars_100g")),
        "fat_g_per_100g": _number(nutriments.get("fat_100g")),
        "saturated_fat_g_per_100g": _number(nutriments.get("saturated-fat_100g")),
        "fiber_g_per_100g": _number(nutriments.get("fiber_100g")),
        "salt_g_per_100g": _number(nutriments.get("salt_100g")),
        "sodium_g_per_100g": _number(nutriments.get("sodium_100g")),
    }
    # OFF stores sodium in grams per 100 g where present; expose mg as a
    # convenience while retaining the original g value.
    sodium_g = nutrition["sodium_g_per_100g"]
    nutrition["sodium_mg_per_100g"] = round(sodium_g * 1000, 2) if sodium_g is not None else None

    return {
        "barcode": product.get("code"),
        "product_name": product.get("product_name") or product.get("product_name_en"),
        "brands": product.get("brands"),
        "quantity": product.get("quantity"),
        "ingredients_text": product.get("ingredients_text") or product.get("ingredients_text_en"),
        "allergens": product.get("allergens"),
        "allergens_tags": product.get("allergens_tags") or [],
        "countries_tags": product.get("countries_tags") or [],
        "categories_tags": product.get("categories_tags") or [],
        "nutrition_data_per": product.get("nutrition_data_per"),
        "completeness": _number(product.get("completeness")),
        "last_modified_t": product.get("last_modified_t"),
        "nutrition_per_100g": nutrition,
        "data_source": "Open Food Facts",
        "data_quality_notice": (
            "Community-contributed product data; values may be incomplete, outdated "
            "or inaccurate. Verify against the current package label."
        ),
        "license_notice": (
            "Open Food Facts data: ODbL database; individual contents: DbCL. "
            "Attribute Open Food Facts and review share-alike obligations before "
            "redistributing a derived database."
        ),
    }

def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

def search_packaged_food(
    query: str,
    limit: int = 8,
    country: str = "en:turkey",
) -> dict[str, Any]:
    query = (query or "").strip()
    if len(query) < 2:
        return {
            "status": "needs_more_detail",
            "message": "Enter at least two characters.",
        }

    limit = max(1, min(int(limit), 20))
    # Legacy endpoint is currently the documented full-text search path.
    # Search endpoint limit is 10 requests/minute/IP: use deliberately, not
    # as-you-type. A country filter is applied when requested.
    params = {
        "search_terms": query,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": limit,
        "fields": FIELDS,
    }
    if country:
        params["tagtype_0"] = "countries"
        params["tag_contains_0"] = "contains"
        params["tag_0"] = country

    data = _request(f"{OFF_BASE}/cgi/search.pl", params=params)
    products = data.get("products") or []
    candidates = []
    for product in products:
        cleaned = _clean_product(product)
        # Do not surface empty/unidentifiable records as useful matches.
        if cleaned.get("barcode") or cleaned.get("product_name"):
            candidates.append(cleaned)

    return {
        "status": "ok" if candidates else "no_results",
        "query": query,
        "country_filter": country or None,
        "returned": len(candidates),
        "candidates": candidates,
        "search_method": "Open Food Facts legacy full-text search endpoint",
        "next_step": "Choose the exact product/barcode, then call get_packaged_food_nutrition.",
        "rate_limit_notice": "Open Food Facts search requests are limited; do not use for autocomplete.",
    }

def get_packaged_food_nutrition(
    barcode: str,
    amount_g: float = 100,
) -> dict[str, Any]:
    barcode = re.sub(r"\s+", "", str(barcode or ""))
    if not barcode or not barcode.isdigit() or len(barcode) < 8 or len(barcode) > 14:
        raise ValueError("Enter a valid product barcode containing 8–14 digits.")

    amount_g = float(amount_g)
    if amount_g <= 0 or amount_g > 10000:
        raise ValueError("amount_g must be > 0 and <= 10000.")

    data = _request(
        f"{OFF_BASE}/api/v3/product/{barcode}",
        params={"fields": FIELDS},
    )
    if data.get("status") != "success" or not isinstance(data.get("product"), dict):
        return {
            "status": "not_found",
            "barcode": barcode,
            "message": "This barcode was not found in Open Food Facts.",
            "data_source": "Open Food Facts",
        }

    product = _clean_product(data["product"])
    per_100 = product["nutrition_per_100g"]
    if product.get("nutrition_data_per") not in (None, "", "100g"):
        return {
            "status": "unsupported_nutrition_basis",
            "barcode": barcode,
            "product": product,
            "message": (
                "The product's nutrition basis is not clearly per 100 g. "
                "Do not scale by grams until the basis is confirmed."
            ),
        }

    factor = amount_g / 100.0
    scaled = {}
    for key, value in per_100.items():
        if key.endswith("_per_100g"):
            scaled[key.replace("_per_100g", f"_for_{amount_g:g}g")] = (
                round(value * factor, 3) if value is not None else None
            )

    return {
        "status": "ok",
        "product": product,
        "amount_g": amount_g,
        "nutrition_for_amount": scaled,
        "nutrition_basis": "Open Food Facts values per 100 g scaled to requested grams.",
        "missing_nutrients": [k for k, v in per_100.items() if v is None],
        "important": (
            "Check the current package label. Missing values are unknown, not zero. "
            "Do not use this gram-scaling method for products reported per 100 ml."
        ),
    }
