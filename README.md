# Polymarket Airdrop Farmer

Automated Polymarket activity bot designed to qualify for potential airdrops through consistent market participation.

## Tech Stack
- Python 3.12
- py-clob-client for Polymarket CLOB API
- Neon Postgres for tracking

## Structure
- `main.py` — Orchestrator
- `api/` — Polymarket API wrappers
- `services/` — Trading strategies, position management
- `models/` — Data models
- `utils/` — Helpers

## Env Vars
See `.env.example`. Requires Polymarket API credentials.

## Run
```bash
pip install -r requirements.txt
python main.py
```

