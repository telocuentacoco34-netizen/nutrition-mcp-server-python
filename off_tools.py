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
    "traces", "traces_tags", "labels", "labels_tags", "serving_size",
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


# Ingredient screening is deliberately conservative. It flags terms for review;
# it does not certify that a product is medically safe or free from cross-contact.
INGREDIENT_GROUPS = {
    "gluten": [
        r"\bwheat\b", r"\bbarley\b", r"\brye\b", r"\bgluten\b",
        r"\btriticale\b", r"\bmalt\b", r"\bseitan\b",
        r"\bbugday\b", r"\barpa\b", r"\bcavdar\b", r"\bgluten\b",
        r"\btritikale\b", r"\bmalt\b", r"\bseitan\b",
    ],
    "oats": [
        r"\boats?\b", r"\bavena\b", r"\byulaf\b",
    ],
    "cow_milk": [
        r"\bmilk\b", r"\bskimmed milk\b", r"\bmilk powder\b",
        r"\bwhey\b", r"\bcasein(?:ate)?\b", r"\blactose\b",
        r"\bbuttermilk\b", r"\bbutter\b", r"\bcream\b",
        r"\bcheese\b", r"\bcurd\b", r"\bmilk solids\b",
        r"\bsut\b", r"\bsut tozu\b", r"\byarim yagli sut\b",
        r"\byagsiz sut\b", r"\bpeynir alti suyu\b", r"\bwhey\b",
        r"\bkazein\b", r"\bkazeinat\b", r"\blaktoz\b",
        r"\bayran\b", r"\btereyagi\b", r"\bkrema\b",
        r"\bpeynir\b", r"\bsut proteini\b", r"\bsut turevleri\b",
    ],
}

def _ingredient_screen(product: dict[str, Any]) -> dict[str, Any]:
    ingredients = product.get("ingredients_text") or ""
    allergens = product.get("allergens") or ""
    traces = product.get("traces") or ""
    searchable = _normalise(" ".join([ingredients, allergens]))
    trace_text = _normalise(traces)

    flags: dict[str, list[str]] = {}
    for group, patterns in INGREDIENT_GROUPS.items():
        found = [pattern for pattern in patterns if re.search(pattern, searchable, re.I)]
        if found:
            flags[group] = found

    trace_flags: dict[str, list[str]] = {}
    for group, patterns in INGREDIENT_GROUPS.items():
        found = [pattern for pattern in patterns if re.search(pattern, trace_text, re.I)]
        if found:
            trace_flags[group] = found

    if not ingredients.strip():
        verdict = "unknown"
        reason = "Ingredient list is missing; suitability cannot be verified."
    elif flags:
        verdict = "flagged"
        reason = "Potentially restricted ingredient/allergen terms were found; verify the label."
    elif trace_flags:
        verdict = "cross_contact_warning"
        reason = "Potential cross-contact/traces information was found; review the package."
    else:
        verdict = "no_match_found"
        reason = (
            "No matching restricted terms were found in the available text. "
            "This is not proof of absence or a cross-contact guarantee."
        )

    return {
        "status": verdict,
        "restricted_terms_found": list(flags.keys()),
        "matched_terms": flags,
        "trace_terms_found": list(trace_flags.keys()),
        "trace_matches": trace_flags,
        "ingredient_list_available": bool(ingredients.strip()),
        "reason": reason,
    }

def _nutrition_quality(nutrition: dict[str, Any], product: dict[str, Any]) -> dict[str, Any]:
    required_g = [
        "energy_kcal_per_100g", "protein_g_per_100g",
        "carbohydrate_g_per_100g", "fat_g_per_100g",
    ]
    required_ml = [
        "energy_kcal_per_100ml", "protein_g_per_100ml",
        "carbohydrate_g_per_100ml", "fat_g_per_100ml",
    ]
    has_g = any(nutrition.get(key) is not None for key in required_g)
    has_ml = any(nutrition.get(key) is not None for key in required_ml)
    required = required_g if has_g or not has_ml else required_ml
    basis = "100g" if required is required_g else "100ml"
    available = [key for key in required if nutrition.get(key) is not None]
    missing = [key for key in required if nutrition.get(key) is None]
    completeness = product.get("completeness")
    return {
        "nutrition_reference_basis": basis,
        "core_nutrients_available": len(available),
        "core_nutrients_expected": len(required),
        "missing_core_nutrients": missing,
        "nutrition_completeness_percent": round(100 * len(available) / len(required)),
        "off_product_completeness": completeness,
        "ingredients_available": bool(
            product.get("ingredients_text") or product.get("ingredients_text_en")
        ),
        "serving_size_available": bool(product.get("serving_size")),
        "last_modified_t": product.get("last_modified_t"),
        "note": (
            "Completeness is a database metadata indicator, not a laboratory accuracy score. "
            "Missing values are unknown, never zero."
        ),
    }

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
        "traces": product.get("traces"),
        "traces_tags": product.get("traces_tags") or [],
        "labels": product.get("labels"),
        "labels_tags": product.get("labels_tags") or [],
        "serving_size": product.get("serving_size"),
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
    amount: float = 100,
    unit: str = "g",
) -> dict[str, Any]:
    """
    Retrieve a product by barcode and scale only against a matching basis.
    unit accepts g, ml, or serving. No density conversion is assumed.
    """
    barcode = re.sub(r"\s+", "", str(barcode or ""))
    if not barcode.isdigit() or not 8 <= len(barcode) <= 14:
        raise ValueError("Enter a valid barcode containing 8–14 digits.")

    amount = float(amount)
    unit = (unit or "g").strip().lower()
    if unit not in {"g", "ml", "serving"}:
        raise ValueError("unit must be 'g', 'ml', or 'serving'.")
    if amount <= 0 or amount > 10000:
        raise ValueError("amount must be > 0 and <= 10000.")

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

    raw = data["product"]
    product = _clean_product(raw)
    nutrition = product["nutrition_per_100g_or_100ml"]
    screening = _ingredient_screen(product)
    quality = _nutrition_quality(nutrition, product)

    if unit in {"g", "ml"}:
        suffix = "100g" if unit == "g" else "100ml"
        keys = [key for key in nutrition if key.endswith("_per_" + suffix)]
        available = {key: nutrition[key] for key in keys if nutrition[key] is not None}
        if not available:
            return {
                "status": "nutrition_basis_unavailable",
                "barcode": barcode,
                "product": product,
                "ingredient_screening": screening,
                "data_quality": quality,
                "requested_amount": amount,
                "requested_unit": unit,
                "message": (
                    f"No nutrition values per 100 {unit} are available. "
                    "No conversion from the other basis was attempted."
                ),
            }
        factor = amount / 100.0
        scaled = {
            key.replace("_per_" + suffix, f"_for_{amount:g}{unit}"): (
                round(value * factor, 3) if value is not None else None
            )
            for key, value in available.items()
        }
        basis_message = f"Only per-100-{unit} values were scaled to the requested amount."
    else:
        # Prefer explicitly supplied per-serving nutrient values.
        nutriments = raw.get("nutriments") or {}
        serving_values = {}
        serving_map = {
            "energy_kcal": "energy-kcal_serving",
            "energy_kj": "energy-kj_serving",
            "protein_g": "proteins_serving",
            "carbohydrate_g": "carbohydrates_serving",
            "sugars_g": "sugars_serving",
            "fat_g": "fat_serving",
            "saturated_fat_g": "saturated-fat_serving",
            "fiber_g": "fiber_serving",
            "salt_g": "salt_serving",
        }
        for output_key, source_key in serving_map.items():
            serving_values[output_key] = _number(nutriments.get(source_key))
        if all(value is None for value in serving_values.values()):
            return {
                "status": "serving_data_unavailable",
                "barcode": barcode,
                "product": product,
                "ingredient_screening": screening,
                "data_quality": quality,
                "message": (
                    "Open Food Facts does not provide usable per-serving values for this product. "
                    "Use a known gram or millilitre amount instead."
                ),
            }
        scaled = {
            key + f"_for_{amount:g}_servings": (
                round(value * amount, 3) if value is not None else None
            )
            for key, value in serving_values.items()
        }
        basis_message = "Explicit per-serving values were multiplied by the requested serving count."

    # Claims are only reported when explicit wording exists in product name/labels.
    claim_text = _normalise(" ".join([
        str(product.get("product_name") or ""),
        str(product.get("labels") or ""),
        " ".join(product.get("labels_tags") or []),
    ]))
    unsweetened_claim = bool(re.search(
        r"\bunsweetened\b|\bno added sugar\b|\bşekersiz\b|\bilave şekersiz\b",
        claim_text,
    ))

    return {
        "status": "ok",
        "product": product,
        "requested_amount": amount,
        "requested_unit": unit,
        "nutrition_for_amount": scaled,
        "nutrition_basis": basis_message,
        "ingredient_screening": screening,
        "data_quality": quality,
        "product_claims": {
            "explicit_unsweetened_wording_found": unsweetened_claim,
            "interpretation": (
                "Explicit wording was found in the product name/labels; verify the package."
                if unsweetened_claim else
                "No explicit unsweetened claim was found. Low sugar values alone do not prove this product is unsweetened."
            ),
        },
        "missing_nutrients": [
            key for key, value in nutrition.items() if value is None
        ],
        "important": (
            "Open Food Facts is community-contributed. Check the current package label. "
            "Ingredient screening is a text-based warning, not a safety certification. "
            "No g-to-ml conversion is performed."
        ),
    }

