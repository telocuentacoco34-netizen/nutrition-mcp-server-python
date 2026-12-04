"""
Open Food Facts read-only integration for packaged foods.

- Global search by default (no country filter unless explicitly requested).
- Searches product name, brand and ingredients using the Open Food Facts
  legacy full-text search endpoint.
- Ranks returned products against the user's query to improve relevance.
- Barcode lookup uses Open Food Facts API v3.
- Missing nutrition values remain None (unknown), never zero.
- Does not automatically retry 503/429 responses, to respect API limits.
"""
import os
import re
import unicodedata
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
    return {"User-Agent": OFF_USER_AGENT, "Accept": "application/json"}

def _request(url: str, params: Optional[dict] = None) -> dict[str, Any]:
    try:
        response = requests.get(
            url, params=params, headers=_headers(), timeout=TIMEOUT_SECONDS
        )
        if response.status_code == 429:
            return {
                "_off_error": "rate_limited",
                "_off_message": (
                    "Open Food Facts istek sınırına ulaşıldı. Bir süre bekleyip "
                    "daha sonra tekrar deneyin."
                ),
            }
        if response.status_code == 503:
            return {
                "_off_error": "temporarily_unavailable",
                "_off_message": (
                    "Open Food Facts şu anda geçici olarak hizmet veremiyor (HTTP 503). "
                    "Bir süre bekleyip tekrar deneyin."
                ),
            }
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Unexpected Open Food Facts response format.")
        return data
    except requests.Timeout as exc:
        raise RuntimeError(
            "Open Food Facts isteği zaman aşımına uğradı. Daha sonra tekrar deneyin."
        ) from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "unknown"
        raise RuntimeError(f"Open Food Facts HTTP {status} hatası döndürdü.") from exc
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Open Food Facts bağlantı hatası: {exc.__class__.__name__}."
        ) from exc
    except ValueError as exc:
        raise RuntimeError("Open Food Facts geçersiz JSON yanıtı döndürdü.") from exc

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
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())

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
    nutrition["sodium_mg_per_100g"] = (
        round(sodium_g * 1000, 2) if sodium_g is not None else None
    )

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
        "nutrition_per_100g_or_100ml": nutrition,
        "data_source": "Open Food Facts",
        "data_quality_notice": (
            "Open Food Facts kullanıcı katkılı bir veritabanıdır. Bilgiler eksik, "
            "eski veya hatalı olabilir; mümkünse güncel ambalaj etiketiyle doğrulayın."
        ),
        "license_notice": (
            "Open Food Facts verileri ODbL veritabanı lisansına, içerikler DbCL "
            "koşullarına tabidir. Ticari yeniden dağıtım öncesinde atıf ve paylaşım "
            "yükümlülükleri incelenmelidir."
        ),
    }

def _query_score(query: str, product: dict[str, Any]) -> int:
    q_tokens = set(_normalise(query).split())
    if not q_tokens:
        return 0
    name = _normalise(product.get("product_name") or product.get("product_name_en"))
    brand = _normalise(product.get("brands"))
    ingredients = _normalise(
        product.get("ingredients_text") or product.get("ingredients_text_en")
    )
    combined = set((name + " " + brand + " " + ingredients).split())
    score = sum(3 for token in q_tokens if token in name.split())
    score += sum(2 for token in q_tokens if token in brand.split())
    score += sum(1 for token in q_tokens if token in ingredients.split())
    # Small bonus for a fully contained phrase in product name or brand.
    phrase = _normalise(query)
    if phrase and (phrase in name or phrase in brand):
        score += 4
    return score

def search_packaged_food(
    query: str,
    limit: int = 8,
    country: str = "",
) -> dict[str, Any]:
    """
    Search Open Food Facts globally by default.
    Set country='en:turkey' only when a Turkey-specific filter is desired.
    """
    query = (query or "").strip()
    if len(query) < 2:
        return {"status": "needs_more_detail", "message": "En az iki karakter girin."}

    limit = max(1, min(int(limit), 20))
    params = {
        "search_terms": query,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": limit,
        "fields": FIELDS,
    }
    if country:
        params.update({
            "tagtype_0": "countries",
            "tag_contains_0": "contains",
            "tag_0": country,
        })

    data = _request(f"{OFF_BASE}/cgi/search.pl", params=params)
    if data.get("_off_error"):
        return {
            "status": data["_off_error"],
            "query": query,
            "message": data.get("_off_message"),
            "data_source": "Open Food Facts",
        }

    products = data.get("products") or []
    candidates = []
    for product in products:
        cleaned = _clean_product(product)
        if cleaned.get("barcode") or cleaned.get("product_name"):
            cleaned["query_relevance_score"] = _query_score(query, product)
            candidates.append(cleaned)

    candidates.sort(key=lambda item: item.get("query_relevance_score", 0), reverse=True)

    return {
        "status": "ok" if candidates else "no_results",
        "query": query,
        "country_filter": country or None,
        "returned": len(candidates),
        "candidates": candidates,
        "search_method": "Open Food Facts full-text search; global unless country is specified",
        "next_step": (
            "Önce marka, ürün adı ve barkodu kontrol edin. Doğru ürünü seçtikten sonra "
            "get_packaged_food_nutrition aracını barkodla çağırın."
        ),
        "rate_limit_notice": (
            "Arama API'sini otomatik tamamlama için kullanmayın. HTTP 429/503 "
            "yanıtlarında bekleyin; otomatik tekrar yapılmaz."
        ),
    }

def get_packaged_food_nutrition(
    barcode: str,
    amount_g: float = 100,
) -> dict[str, Any]:
    barcode = re.sub(r"\s+", "", str(barcode or ""))
    if not barcode.isdigit() or not 8 <= len(barcode) <= 14:
        raise ValueError("8–14 rakamdan oluşan geçerli bir barkod girin.")

    amount_g = float(amount_g)
    if amount_g <= 0 or amount_g > 10000:
        raise ValueError("amount_g 0'dan büyük ve 10000 veya daha küçük olmalıdır.")

    data = _request(
        f"{OFF_BASE}/api/v3/product/{barcode}",
        params={"fields": FIELDS},
    )
    if data.get("_off_error"):
        return {
            "status": data["_off_error"],
            "barcode": barcode,
            "message": data.get("_off_message"),
            "data_source": "Open Food Facts",
        }

    if data.get("status") != "success" or not isinstance(data.get("product"), dict):
        return {
            "status": "not_found",
            "barcode": barcode,
            "message": "Bu barkod Open Food Facts'te bulunamadı.",
            "data_source": "Open Food Facts",
        }

    product = _clean_product(data["product"])
    basis = product.get("nutrition_data_per")
    if basis not in (None, "", "100g"):
        return {
            "status": "unsupported_nutrition_basis",
            "barcode": barcode,
            "product": product,
            "message": (
                "Besin tablosu 100 g bazında değil. Gram üzerinden ölçekleme yapılmadı. "
                "100 ml verisini gram kabul etmeyin."
            ),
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
        "nutrition_basis": "100 g verileri istenen gramaja ölçeklendi.",
        "missing_nutrients": [key for key, value in per_100.items()
                              if key.endswith("_per_100g") and value is None],
        "important": (
            "Eksik değerler sıfır değil, bilinmiyor demektir. Ürün etiketini kontrol edin. "
            "Sıvı ürünlerde 100 ml değerlerini gram değerleriyle karıştırmayın."
        ),
    }
