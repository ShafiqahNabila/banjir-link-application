# BanjirLink

Flood report and response coordination for Malaysia. Residents report floods, a GenAI model turns messy reports into prioritised incidents, and officers decide where help goes first.

Final Capstone Project, December 2026.

## Run locally

```bash
python -m venv banjirlink
# Windows: banjirlink\Scripts\activate    macOS/Linux: source banjirlink/bin/activate
pip install -r requirements.txt
cp .env.example .env      # Windows: copy .env.example .env
uvicorn app.main:app --reload
```

Open http://localhost:8000 and http://localhost:8000/health

## Run with Docker

```bash
docker compose up --build
```

## Run tests

```bash
pytest -v
```

## Tech stack

FastAPI, Jinja + HTMX, Supabase (PostgreSQL + Auth), LangGraph + OpenAI API, Leaflet + OpenStreetMap, pytest, Locust, sqlmap, Docker, GitHub Actions, Render.
