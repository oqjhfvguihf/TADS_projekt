import secrets
from urllib.parse import urlsplit

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.forms import FormularzLogowania
from app.models import Uzytkownik
from app.services import lista_lokali

auth_bp = Blueprint("auth", __name__)
FIKCYJNY_HASH = generate_password_hash(secrets.token_urlsafe(32))


def _czy_bezpieczny_cel(cel):
    if not isinstance(cel, str) or not cel:
        return False
    if "\\" in cel or any(ord(znak) < 32 or ord(znak) == 127 for znak in cel):
        return False
    czesci = urlsplit(cel)
    return (
        czesci.scheme == ""
        and czesci.netloc == ""
        and czesci.path.startswith("/")
        and not czesci.path.startswith("//")
    )


@auth_bp.route("/logowanie", methods=["GET", "POST"])
def logowanie():
    if current_user.is_authenticated:
        return redirect(url_for("auth.konto"))

    formularz = FormularzLogowania()
    if formularz.validate_on_submit():
        uzytkownik = db.session.scalar(
            select(Uzytkownik).where(Uzytkownik.login == formularz.login.data)
        )
        haslo_poprawne = (
            uzytkownik.sprawdz_haslo(formularz.haslo.data)
            if uzytkownik is not None
            else check_password_hash(FIKCYJNY_HASH, formularz.haslo.data)
        )
        if uzytkownik is None or not uzytkownik.aktywne or not haslo_poprawne:
            flash("Nieprawidłowy login lub hasło.", "danger")
            return render_template("auth/logowanie.html", formularz=formularz)

        cel = request.args.get("next")
        session.clear()
        if not login_user(uzytkownik):
            flash("Nieprawidłowy login lub hasło.", "danger")
            return render_template("auth/logowanie.html", formularz=formularz)

        flash("Zalogowano pomyślnie.", "success")
        if _czy_bezpieczny_cel(cel):
            return redirect(cel)
        return redirect(url_for("auth.konto"))

    return render_template("auth/logowanie.html", formularz=formularz)


@auth_bp.route("/wylogowanie", methods=["POST"])
@login_required
def wylogowanie():
    logout_user()
    session.clear()
    flash("Wylogowano.", "info")
    return redirect(url_for("auth.logowanie"))


@auth_bp.route("/konto", methods=["GET"])
@login_required
def konto():
    liczba_lokali = len(lista_lokali(current_user))
    return render_template("auth/konto.html", liczba_lokali=liczba_lokali)