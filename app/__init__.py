import os
import time
from datetime import date

from flask import Flask, g

from app.commands import zarejestruj_komendy
from app.config import KONFIGURACJE
from app.extensions import csrf, db, login_manager, migrate


def create_app(nazwa_konfiguracji=None):
    klucz = nazwa_konfiguracji or os.environ.get("FLASK_CONFIG", "development")
    klasa_konfiguracji = KONFIGURACJE.get(klucz)
    if klasa_konfiguracji is None:
        raise ValueError(f"Nieznana konfiguracja: {klucz}")

    app = Flask(__name__)
    app.config.from_object(klasa_konfiguracji)
    app.json.ensure_ascii = False

    if not app.config.get("DEBUG") and not app.config.get("TESTING"):
        if not app.config.get("SECRET_KEY"):
            raise RuntimeError("Brak zmiennej SECRET_KEY dla trybu produkcyjnego.")
        if not app.config.get("SQLALCHEMY_DATABASE_URI"):
            raise RuntimeError("Brak zmiennej DATABASE_URL dla trybu produkcyjnego.")

    @app.before_request
    def uruchom_stoper():
        g.start = time.perf_counter()

    @app.after_request
    def dopisz_czas_odpowiedzi(odpowiedz):
        if hasattr(g, "start"):
            czas_ms = (time.perf_counter() - g.start) * 1000
            odpowiedz.headers["X-Czas-Ms"] = f"{czas_ms:.2f}"
        return odpowiedz

    @app.context_processor
    def dane_wspolne():
        return {"rok_biezacy": date.today().year}

    from app import models  

    db.init_app(app)
    czy_sqlite = app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite")
    migrate.init_app(app, db, render_as_batch=czy_sqlite)
    csrf.init_app(app)
    login_manager.init_app(app)

    zarejestruj_komendy(app)

    return app