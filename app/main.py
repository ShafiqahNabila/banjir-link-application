"""BanjirLink - main FastAPI application.

Day 1: a home page and a health check, so we can confirm deployment works.
"""
import os

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

APP_ENV = os.getenv("APP_ENV", "development")

app = FastAPI(
    title="BanjirLink",
    description="Flood report and response coordination for Malaysia",
    version="0.1.0",
    # Hide the auto-generated API docs in production
    docs_url=None if APP_ENV == "production" else "/docs",
    redoc_url=None,
)

BASE_DIR = os.path.dirname(__file__)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, "index.html", {"env": APP_ENV})


@app.get("/health")
def health():
    """Used by Render and by our tests to check the app is running."""
    return {"status": "ok", "env": APP_ENV}
