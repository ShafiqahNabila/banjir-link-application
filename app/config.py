"""App settings, read from environment variables (.env locally, Render in production)."""
import os

from dotenv import load_dotenv

load_dotenv()

APP_ENV = os.getenv("APP_ENV", "development")
IS_PRODUCTION = APP_ENV == "production"

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_PUBLISHABLE_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "")

# Where Supabase sends users after they click the verification link
SITE_URL = os.getenv("SITE_URL", "http://localhost:8000")

# Turn off the MX (mail server) check if needed, e.g. in automated tests
CHECK_EMAIL_MX = os.getenv("CHECK_EMAIL_MX", "true").lower() == "true"

# OpenAI (the AI steps are skipped if no key is set; reports stay "pending")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# OpenStreetMap asks apps to identify themselves when using their free location lookup
NOMINATIM_USER_AGENT = os.getenv(
    "NOMINATIM_USER_AGENT", "BanjirLink/0.1 (student capstone project, Malaysia)"
)
