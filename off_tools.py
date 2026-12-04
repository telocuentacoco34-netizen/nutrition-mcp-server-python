"""
Open Food Facts integration for packaged foods.

Text search: Search-a-licious (dedicated full-text search service).
Barcode lookup: Open Food Facts Product API v3.
Missing nutrients remain None (unknown), never zero.
"""
import os
import re
import unicodedata
from typing import Any, Optional

import requests

OFF_PRODUCT_BASE = "https://world.openfoodfacts.org"
OFF_SEARCH_BASE = "https://search.openfoodfacts.org"
OFF_USER_AGENT = os.getenv(
    "OFF_USER_AGENT",
    "PersonalNutritionRecipeCoach/0.3 (contact: configure OFF_USER_AGENT in Render)",
)
TIMEOUT_SECONDS = 20

PRODUCT_FIELDS = [
    "code", "product_name", "product_name_en", "brands", "quantity",
    "ingredients_text", "ingredients_text_en", "allergens", "allergens_tags",
    "nutriments", "nutrition_data_per", "nutrition_data_prepared_per",
    "countries_tags", "categories_tags", "completeness", "last_modified_t",
]

def _headers() -> dict[str, str]:
    return {
        "User-Agent": OFF_USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

def _get_json(url: str, params: Optional[dict] = None) -> dict[str, Any]:
    try:
        response = requests.get(url, params=params, headers=_headers(), timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Unexpected JSON response")
        return result
    except requests.Timeout as exc:
        raise RuntimeError("Open Food Facts request timed out.") from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        if status in (429, 503):
            raise RuntimeError(
                f"Open Food Facts temporarily unavailable (HTTP {status}). "
                "Wait before trying again; no automatic retry was made."
            ) from exc
        raise RuntimeError(f"Open Food Facts returned HTTP {status}.") from exc
    except requests.RequestException as exc:
        raise RuntimeError(f"Open Food Facts connection error: {exc.__class__.__name__}.") from exc
    except ValueError as exc:
        raise RuntimeError("Open Food Facts returned invalid JSON.") from exc

def _post_json(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        response = requests.post(
            url, json=payload, headers=_headers(), timeout=TIMEOUT_SECONDS
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Unexpected JSON response")
        return result
    except requests.Timeout as exc:
        raise RuntimeError("Search-a-licious request timed out.") from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        detail = ""
        try:
            body = exc.response.json()
            detail = str(body.get("detail") or body.get("errors") or "")[:500]
        except Exception:
            pass
        raise RuntimeError(
            f"Open Food Facts Search-a-licious returned HTTP {status}. {detail} "
            "No automatic retry was made."
        ) from exc
    except requests.RequestException as exc:
        raise RuntimeError(f"Search-a-licious connection error: {exc.__class__.__name__}.") from exc
    except ValueError as exc:
        raise RuntimeError("Search-a-licious returned invalid JSON.") from exc

def _number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

def _normalise(value: Any) -> str:
    text = str(value or "").casefold()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())

def _clean_product(product: dict[str, Any]) -> dict[str, Any]:
    nutriments = product.get("nutriments") or {}
    nutrition = {
        "energy_kcal_per_100g": _number(nutriments.get("energy-kcal_100g")),
        "energy_kj_per_100g": _number(nutriments.get("energy-kj_100g")),
        "energy_kcal_per_100ml": _number(nutriments.get("energy-kcal_100ml")),
        "energy_kj_per_100ml": _number(nutriments.get("energy-kj_100ml")),
        "protein_g_per_100g": _number(nutriments.get("proteins_100g")),
        "carbohydrate_g_per_100g": _number(nutriments.get("carbohydrates_100g")),
        "sugars_g_per_100g": _number(nutriments.get("sugars_100g")),
        "fat_g_per_100g": _number(nutriments.get("fat_100g")),
        "saturated_fat_g_per_100g": _number(nutriments.get("saturated-fat_100g")),
        "fiber_g_per_100g": _number(nutriments.get("fiber_100g")),
        "salt_g_per_100g": _number(nutriments.get("salt_100g")),
        "sodium_g_per_100g": _number(nutriments.get("sodium_100g")),
        "protein_g_per_100ml": _number(nutriments.get("proteins_100ml")),
        "carbohydrate_g_per_100ml": _number(nutriments.get("carbohydrates_100ml")),
        "sugars_g_per_100ml": _number(nutriments.get("sugars_100ml")),
        "fat_g_per_100ml": _number(nutriments.get("fat_100ml")),
        "saturated_fat_g_per_100ml": _number(nutriments.get("saturated-fat_100ml")),
        "fiber_g_per_100ml": _number(nutriments.get("fiber_100ml")),
        "salt_g_per_100ml": _number(nutriments.get("salt_100ml")),
    }
    sodium_g = nutrition["sodium_g_per_100g"]
    nutrition["sodium_mg_per_100g"] = round(sodium_g * 1000, 2) if sodium_g is not None else None
    return {
        "barcode": product.get("code") or product.get("id"),
        "product_name": product.get("product_name") or product.get("product_name_en")
                        or product.get("name"),
        "brands": product.get("brands") or product.get("brand"),
        "quantity": product.get("quantity"),
        "ingredients_text": product.get("ingredients_text") or product.get("ingredients_text_en"),
        "allergens": product.get("allergens"),
        "allergens_tags": product.get("allergens_tags") or [],
        "countries_tags": product.get("countries_tags") or [],
        "categories_tags": product.get("categories_tags") or [],
        "nutrition_data_per": product.get("nutrition_data_per"),
        "completeness": _number(product.get("completeness")),
        "last_modified_t": product.get("last_modified_t"),
        "nutrition_per_100g_or_100ml": nutrition,
        "data_source": "Open Food Facts",
        "data_quality_notice": (
            "Community-contributed product data may be incomplete, outdated or inaccurate. "
            "Verify against the current package label."
        ),
        "license_notice": (
            "Open Food Facts database is under ODbL and individual contents under DbCL. "
            "Review attribution and share-alike obligations before commercial redistribution."
        ),
    }

def _extract_hits(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Handle common Elasticsearch-style and wrapped Search-a-licious response shapes."""
    hits = data.get("hits")
    if isinstance(hits, dict):
        rows = hits.get("hits") or []
        output = []
        for row in rows:
            if isinstance(row, dict):
                source = row.get("_source") or row.get("document") or row
                if isinstance(source, dict):
                    output.append(source)
        return output
    if isinstance(hits, list):
        return [x.get("_source", x) for x in hits if isinstance(x, dict)]
    for key in ("results", "products", "documents", "items"):
        rows = data.get(key)
        if isinstance(rows, list):
            return [x.get("_source", x) if isinstance(x, dict) else {} for x in rows]
    return []

def search_packaged_food(
    query: str,
    limit: int = 8,
    country: str = "",
) -> dict[str, Any]:
    """
    Full-text search through Search-a-licious.
    Turkish and English are searched together. Country filtering is off by default.
    The optional country argument is retained for compatibility with main.py.
    """
    query = (query or "").strip()
    if len(query) < 2:
        return {"status": "needs_more_detail", "message": "Enter at least two characters."}
    limit = max(1, min(int(limit), 20))

    payload: dict[str, Any] = {
        "q": query,
        "page": 1,
        "page_size": limit,
        "langs": ["tr", "en"],
        "boost_phrase": True,
        "fields": PRODUCT_FIELDS,
    }
    # Do not inject country filters unless explicitly requested. Search syntax
    # is service-config dependent, so country is reported as a requested filter
    # rather than silently translated into an unverified Lucene field.
    if country:
        payload["q"] = f'{query} countries_tags:"{country}"'

    data = _post_json(f"{OFF_SEARCH_BASE}/search", payload)
    rows = _extract_hits(data)
    candidates = []
    for row in rows:
        cleaned = _clean_product(row)
        if cleaned.get("barcode") or cleaned.get("product_name"):
            candidates.append(cleaned)

    total = None
    raw_hits = data.get("hits")
    if isinstance(raw_hits, dict):
        total_value = raw_hits.get("total")
        total = total_value.get("value") if isinstance(total_value, dict) else total_value
    if total is None:
        total = data.get("count") or data.get("total")

    return {
        "status": "ok" if candidates else "no_results",
        "query": query,
        "country_filter": country or None,
        "returned": len(candidates),
        "total_matches": total,
        "candidates": candidates,
        "search_method": "Open Food Facts Search-a-licious full-text API",
        "languages": ["tr", "en"],
        "next_step": "Choose the exact product and barcode, then call get_packaged_food_nutrition.",
        "notice": "Search-a-licious result schema may evolve; verify product identity and label data.",
    }

def get_packaged_food_nutrition(
    barcode: str,
    amount_g: float = 100,
) -> dict[str, Any]:
    barcode = re.sub(r"\s+", "", str(barcode or ""))
    if not barcode.isdigit() or not 8 <= len(barcode) <= 14:
        raise ValueError("Enter a valid barcode containing 8–14 digits.")
    amount_g = float(amount_g)
    if amount_g <= 0 or amount_g > 10000:
        raise ValueError("amount_g must be > 0 and <= 10000.")

    data = _get_json(
        f"{OFF_PRODUCT_BASE}/api/v3/product/{barcode}",
        params={"fields": ",".join(PRODUCT_FIELDS)},
    )
    if data.get("status") != "success" or not isinstance(data.get("product"), dict):
        return {
            "status": "not_found",
            "barcode": barcode,
            "message": "This barcode was not found in Open Food Facts.",
            "data_source": "Open Food Facts",
        }

    product = _clean_product(data["product"])
    basis = product.get("nutrition_data_per")
    if basis not in (None, "", "100g"):
        return {
            "status": "unsupported_nutrition_basis",
            "barcode": barcode,
            "product": product,
            "message": "Nutrition basis is not 100 g; gram scaling was not performed.",
        }

    per_100 = product["nutrition_per_100g_or_100ml"]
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
        "nutrition_basis": "100 g values scaled to requested grams.",
        "missing_nutrients": [
            key for key, value in per_100.items()
            if key.endswith("_per_100g") and value is None
        ],
        "important": (
            "Missing values are unknown, not zero. Check the package label. "
            "Do not treat per-100-ml values as per-100-g values."
        ),
    }
