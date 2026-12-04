import os
from typing import Any
import requests

BASE_URL = "https://api.nal.usda.gov/fdc/v1"
NUTRIENT_IDS = {"energy_kcal": {1008, 2048}, "protein_g": {1003}, "fat_g": {1004}, "carbohydrate_g": {1005}, "fiber_g": {1079}, "sugars_g": {2000}, "saturated_fat_g": {1258}, "sodium_mg": {1093}}

def _key():
    value = os.getenv("USDA_API_KEY", "").strip()
    if not value: raise RuntimeError("USDA_API_KEY is not configured.")
    return value

def _request(method, path, **kwargs):
    params = {"api_key": _key(), **kwargs.pop("params", {})}
    response = requests.request(method, BASE_URL + path, params=params, timeout=25, **kwargs)
    response.raise_for_status(); return response.json()

def search_food_items(query: str, limit: int = 8) -> dict[str, Any]:
    query = (query or "").strip()
    if len(query) < 2: return {"status":"needs_more_detail","message":"Enter at least two characters."}
    limit = max(1, min(int(limit), 20))
    payload = {"query":query,"pageSize":limit,"pageNumber":1,"dataType":["Foundation","SR Legacy","Survey (FNDDS)","Branded"]}
    data = _request("POST", "/foods/search", json=payload)
    candidates = [{"fdc_id":x.get("fdcId"),"description":x.get("description"),"data_type":x.get("dataType"),"brand_owner":x.get("brandOwner"),"brand_name":x.get("brandName"),"gtin_upc":x.get("gtinUpc"),"ingredients":x.get("ingredients")} for x in data.get("foods", [])]
    return {"status":"ok" if candidates else "no_results","query":query,"total_hits_reported":data.get("totalHits"),"candidates":candidates,"next_step":"Choose the matching record and use its fdc_id for nutrition."}

def _nutrients(food):
    found = {}
    for item in food.get("foodNutrients", []):
        n = item.get("nutrient", {}); nid = n.get("id", item.get("nutrientId")); amount = item.get("amount", item.get("value"))
        if amount is None: continue
        for name, ids in NUTRIENT_IDS.items():
            if nid in ids and (name not in found or nid == 1008): found[name] = float(amount)
    if "energy_kcal" not in found:
        for item in food.get("foodNutrients", []):
            n = item.get("nutrient", {})
            if n.get("id", item.get("nutrientId")) == 1062:
                amount = item.get("amount", item.get("value"))
                if amount is not None: found["energy_kcal"] = float(amount) / 4.184; break
    return {name:found.get(name) for name in NUTRIENT_IDS}

def get_nutrition_by_id(fdc_id: int, amount_g: float = 100) -> dict[str, Any]:
    amount_g = float(amount_g)
    if amount_g <= 0 or amount_g > 10000: raise ValueError("amount_g must be > 0 and <= 10000.")
    food = _request("GET", f"/food/{int(fdc_id)}"); base = _nutrients(food); factor = amount_g / 100
    scaled = {k:(round(v*factor, 2) if v is not None else None) for k,v in base.items()}
    return {"status":"ok","fdc_id":food.get("fdcId",int(fdc_id)),"description":food.get("description"),"data_type":food.get("dataType"),"brand_owner":food.get("brandOwner"),"amount_g":amount_g,"nutrition":scaled,"nutrition_basis":"USDA record scaled from 100 g; null means the database did not provide that nutrient.","warning":"Values vary by variety, brand and preparation. Check packaged-food labels when available."}

def calculate_nutrition(query: str, amount_g: float = 100) -> dict[str, Any]:
    result = search_food_items(query, 8); candidates = result.get("candidates", [])
    if not candidates: return result
    norm = " ".join(query.lower().split())
    exact = [x for x in candidates if " ".join((x.get("description") or "").lower().split()) == norm]
    if len(exact) == 1:
        answer = get_nutrition_by_id(exact[0]["fdc_id"], amount_g); answer["match_selection"] = "exact description match"; return answer
    return {"status":"choose_food","query":query,"message":"Multiple possible records. Choose the correct food before calculation; no result was selected automatically.","candidates":candidates}
