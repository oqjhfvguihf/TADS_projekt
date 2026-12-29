from datetime import date
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.forms import ETYKIETY_MEDIOW, ETYKIETY_OGRZEWANIA, FormularzLokalu, FormularzUsuniecia
from app.services import (
    BladKonfliktu,
    BladWalidacji,
    BrakZasobu,
    MIN_ROK,
    dodaj_lokal,
    dostepne_lata,
    lista_lokali,
    podsumowanie_lokali,
    podsumowanie_mediow,
    usun_lokal,
    waliduj_int,
)

panel_bp = Blueprint("panel", __name__)
MAKS_INT32 = 2_147_483_647


@panel_bp.route("/", methods=["GET"])
@login_required
def dashboard():
    lata = dostepne_lata(current_user)
    if "rok" not in request.args:
        rok_wybrany = lata[0] if lata else None
    else:
        surowy_rok = request.args.get("rok", "").strip()
        if not surowy_rok:
            rok_wybrany = None
        else:
            try:
                rok_wybrany = waliduj_int(surowy_rok, "Rok", MIN_ROK, date.today().year)
            except BladWalidacji:
                flash("Niepoprawny parametr roku — pokazano wszystkie lata.", "warning")
                rok_wybrany = None

    media = podsumowanie_mediow(current_user, rok=rok_wybrany)
    lokale = podsumowanie_lokali(current_user, rok=rok_wybrany)
    suma_kosztow = sum((w["suma_kosztow"] for w in media), Decimal("0"))
    liczba_odczytow = sum(w["liczba"] for w in media)

    return render_template(
        "panel/dashboard.html",
        lata=lata,
        rok_wybrany=rok_wybrany,
        media=media,
        lokale=lokale,
        suma_kosztow=suma_kosztow,
        liczba_odczytow=liczba_odczytow,
        etykiety_mediow=ETYKIETY_MEDIOW,
        etykiety_ogrzewania=ETYKIETY_OGRZEWANIA,
    )


@panel_bp.route("/lokale", methods=["GET"])
@login_required
def lokale_lista():
    lokale = lista_lokali(current_user)
    return render_template(
        "panel/lokale.html",
        lokale=lokale,
        etykiety_ogrzewania=ETYKIETY_OGRZEWANIA,
    )


@panel_bp.route("/lokale/nowy", methods=["GET", "POST"])
@login_required
def lokal_nowy():
    formularz = FormularzLokalu()
    if formularz.validate_on_submit():
        try:
            lokal = dodaj_lokal(
                uzytkownik=current_user,
                nazwa=formularz.nazwa.data,
                miasto=formularz.miasto.data,
                powierzchnia_m2=formularz.powierzchnia_m2.data,
                typ_ogrzewania=formularz.typ_ogrzewania.data,
                szerokosc_geo=formularz.szerokosc_geo.data,
                dlugosc_geo=formularz.dlugosc_geo.data,
            )
        except (BladKonfliktu, BladWalidacji) as exc:
            flash(str(exc), "danger")
            return render_template("panel/lokal_form.html", formularz=formularz)

        if lokal.szerokosc_geo is None:
            flash(
                f"Dodano lokal '{lokal.nazwa}', ale nie udało się ustalić współrzędnych dla miasta '{lokal.miasto}'.",
                "warning",
            )
        else:
            flash(f"Dodano lokal '{lokal.nazwa}'.", "success")
        return redirect(url_for("panel.lokale_lista"))

    return render_template("panel/lokal_form.html", formularz=formularz)


@panel_bp.route("/lokale/<int:lokal_id>/usun", methods=["POST"])
@login_required
def lokal_usun(lokal_id):
    if lokal_id <= 0 or lokal_id > MAKS_INT32:
        abort(404)
    formularz = FormularzUsuniecia()
    if not formularz.validate_on_submit():
        abort(400)
    try:
        usun_lokal(lokal_id, current_user)
    except BrakZasobu:
        abort(404)
    flash("Usunięto lokal.", "info")
    return redirect(url_for("panel.lokale_lista"))