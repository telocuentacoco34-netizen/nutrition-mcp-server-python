# Personal Nutrition MCP for Claude.ai

Remote MCP server for USDA FoodData Central.

## Tools
- `search_food(query, limit=8)`: returns USDA candidate records.
- `get_food_nutrition(fdc_id, amount_g=100)`: returns nutrition for a selected record and gram amount.
- `search_and_calculate_nutrition(query, amount_g=100)`: calculates only for a unique exact description match; otherwise returns candidates.

Missing nutrient values are `null`, not zero. Portion guessing is deliberately avoided; use gram weights.

## Render deployment
Push these files to the root of your GitHub repository, replacing matching files. In Render create a Blueprint from the repo, or a Web Service using build command `pip install -r requirements.txt` and start command `python main.py`.

Set these Render environment variables:
- `USDA_API_KEY`: your private FoodData Central key.
- `MCP_ACCESS_TOKEN`: a different random secret of at least 24 characters.

Do not share either secret in chat or commit them to GitHub.

## Claude.ai custom connector
- URL: `https://YOUR-RENDER-SERVICE.onrender.com/mcp`
- Authentication: No sign in
- Request header: `Authorization`
- Value: `Bearer YOUR_MCP_ACCESS_TOKEN`

## Scope
This first version uses USDA only. Open Food Facts and TÜRKOMP are not connected yet. Render free services may sleep while idle. USDA data can vary by food record; select the correct record and check packaged-food labels.
