import os


def _normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


def _parse_cors_origins(raw: str):
    cleaned = (raw or "*").strip()
    if cleaned == "*":
        return "*"
    origins = [origin.strip() for origin in cleaned.split(",") if origin.strip()]
    return origins or "*"


class Config:
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(
        os.environ.get(
            "DATABASE_URL",
            "postgresql+psycopg2://chemo:chemo_secret@db:5432/chemo_db",
        )
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MODEL_DIR = os.environ.get("MODEL_DIR", "/app/models")
    CORS_ORIGINS = _parse_cors_origins(os.environ.get("CORS_ORIGINS", "*"))
