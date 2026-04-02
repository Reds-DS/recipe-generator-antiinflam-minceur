# Recipe Generator v2

AI-powered cookbook recipe generator for French cuisine targeting people in France.

## Key constraints
- All recipes are fixed at **2 servings** — never change this
- Diet: **low-GI only** in v1
- Nutrition from **CIQUAL** (primary) + Open Food Facts (fallback) — never from LLM
- Air fryer settings validated against `data/air_fryer_baselines.json`

## Setup
```bash
cp .env.example .env  # add ANTHROPIC_API_KEY
docker compose build
docker compose run app build-nutrition-db  # downloads CIQUAL 2025 CSV
```

## Run
```bash
docker compose run app generate --appliance air-fryer
docker compose run app nutrition-lookup "poulet"
docker compose run app validate-recipe data/generated_recipes/recipe.json
```

## Architecture
6-stage pipeline: Ideation → Draft → Diet check → Nutrition → Cooking validation → Format
See plan at: C:\Users\terja\.claude\plans\giggly-popping-gadget.md
