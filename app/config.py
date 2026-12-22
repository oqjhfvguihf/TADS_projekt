import os
from pathlib import Path
from dotenv import load_dotenv

KATALOG_GLOWNY = Path(__file__).resolve().parent.parent
load_dotenv(KATALOG_GLOWNY / ".env")


def adres_bazy(domyslny):
    adres = os.environ.get("DATABASE_URL") or domyslny
    if adres.startswith("postgres://"):
        return adres.replace("postgres://", "postgresql://", 1)
    return adres


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    API_TOKEN_WAZNOSC_S = 3600
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024


class DevConfig(Config):
    DEBUG = True
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-tylko-lokalnie")
    SQLALCHEMY_DATABASE_URI = adres_bazy(
        f"sqlite:///{(KATALOG_GLOWNY / 'instance' / 'media.db').as_posix()}"
    )


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SECRET_KEY = "klucz-testowy"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


class ProdConfig(Config):
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = adres_bazy("")


KONFIGURACJE = {
    "development": DevConfig,
    "testing": TestConfig,
    "production": ProdConfig,
}