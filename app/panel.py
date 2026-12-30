from datetime import date
from decimal import Decimal

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.forms import (
    ETYKIETY_MEDIOW,
    ETYKIETY_OGRZEWANIA,
    FormularzLokalu,
    FormularzOdczytu,
    FormularzUsuniecia,
    FormularzImportuCSV,
)
from app.models import DOSTEPNE_MEDIA
from app.services import (
    BladKonfliktu,
    BladWalidacji,
    BrakZasobu,
    MIN_ROK,
    SORTOWANIE_ODCZYTOW,
    ZRODLO_ARCHIWUM,
    ZRODLO_BRAK,
    ZRODLO_CSV,
    ZRODLO_PROGNOZA,
    ZRODLO_RECZNE,
    dodaj_lokal,
    dodaj_odczyt,
    dostepne_lata,
    lista_lokali,
    podsumowanie_lokali,
    podsumowanie_mediow,
    szukaj_odczytow,
    usun_lokal,
    usun_odczyt,
    waliduj_int,
    waliduj_wybor,
)
from app.data_import import (
    BladImportu,
    DOZWOLONE_KOLUMNY,
    MAKS_WIERSZY,
    WYMAGANE_KOLUMNY,
    importuj_odczyty_csv,
)
from app.analysis import (
    eksportuj_odczyty_csv,
    koszty_wedlug_mediow,
    oblicz_korelacje,
    pobierz_odczyty_rekordy,
    porownanie_lokali,
    statystyki_miesieczne,
    wykres_koszty_miesieczne,
    wykres_udzial_mediow,
    wykres_zuzycie_vs_temperatura,
    zbuduj_dataframe,
)
from app.decorators import wymaga_roli

panel_bp = Blueprint("panel", __name__)
MAKS_INT32 = 2_147_483_647
NA_STRONE_ODCZYTY = 20

ETYKIETY_ZRODEL_POGODY = {
    ZRODLO_ARCHIWUM: "Open-Meteo (archiwum)",
    ZRODLO_PROGNOZA: "Open-Meteo (prognoza)",
    ZRODLO_RECZNE: "Ręczne",
    ZRODLO_CSV: "CSV",
    ZRODLO_BRAK: "Brak",
}

OPCJE_SORTOWANIA = [
    ("-data", "Data: od najnowszych"),
    ("data", "Data: od najstarszych"),
    ("-koszt", "Koszt: malejąco"),
    ("koszt", "Koszt: rosnąco"),
    ("-zuzycie", "Zużycie: malejąco"),
    ("zuzycie", "Zużycie: rosnąco"),
    ("medium", "Medium: A–Z"),
    ("-medium", "Medium: Z–A"),
]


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


@panel_bp.route("/odczyty", methods=["GET"])
@login_required
def odczyty_lista():
    lokale = lista_lokali(current_user)
    lata = dostepne_lata(current_user)

    lokal_raw = request.args.get("lokal_id", "").strip()
    lokal_wybrany = None
    if lokal_raw:
        try:
            lokal_wybrany = waliduj_int(lokal_raw, "Lokal", 1, MAKS_INT32)
        except BladWalidacji:
            flash("Niepoprawny parametr lokalu — pokazano wszystkie lokale.", "warning")

    medium_raw = request.args.get("medium", "").strip()
    medium_wybrane = None
    if medium_raw:
        try:
            medium_wybrane = waliduj_wybor(medium_raw, DOSTEPNE_MEDIA, "Medium")
        except BladWalidacji:
            flash("Niepoprawny parametr medium — pokazano wszystkie media.", "warning")

    rok_raw = request.args.get("rok", "").strip()
    rok_wybrany = None
    if rok_raw:
        try:
            rok_wybrany = waliduj_int(rok_raw, "Rok", MIN_ROK, date.today().year)
        except BladWalidacji:
            flash("Niepoprawny parametr roku — pokazano wszystkie lata.", "warning")

    sortuj_wybrane = request.args.get("sortuj", "-data").strip() or "-data"
    if sortuj_wybrane not in SORTOWANIE_ODCZYTOW:
        flash("Niepoprawny parametr sortowania — ustawiono domyślne.", "warning")
        sortuj_wybrane = "-data"

    strona_raw = request.args.get("strona", "1").strip()
    strona = 1
    if strona_raw:
        try:
            strona = waliduj_int(strona_raw, "Strona", 1, 10_000)
        except BladWalidacji:
            flash("Niepoprawny numer strony — pokazano pierwszą stronę.", "warning")

    wynik = szukaj_odczytow(
        uzytkownik=current_user,
        lokal_id=lokal_wybrany,
        medium=medium_wybrane,
        rok=rok_wybrany,
        sortuj=sortuj_wybrane,
        strona=strona,
        na_strone=NA_STRONE_ODCZYTY,
    )
    if wynik["stron"] > 0 and strona > wynik["stron"]:
        strona = wynik["stron"]
        wynik = szukaj_odczytow(
            uzytkownik=current_user,
            lokal_id=lokal_wybrany,
            medium=medium_wybrane,
            rok=rok_wybrany,
            sortuj=sortuj_wybrane,
            strona=strona,
            na_strone=NA_STRONE_ODCZYTY,
        )

    return render_template(
        "panel/odczyty.html",
        wynik=wynik,
        lokale=lokale,
        lata=lata,
        lokal_wybrany=lokal_wybrany,
        medium_wybrane=medium_wybrane,
        rok_wybrany=rok_wybrany,
        sortuj_wybrane=sortuj_wybrane,
        opcje_sortowania=OPCJE_SORTOWANIA,
        etykiety_mediow=ETYKIETY_MEDIOW,
        etykiety_zrodel_pogody=ETYKIETY_ZRODEL_POGODY,
    )


@panel_bp.route("/odczyty/nowy", methods=["GET", "POST"])
@login_required
def odczyt_nowy():
    lokale = lista_lokali(current_user)
    if not lokale:
        flash("Najpierw dodaj lokal, zanim wprowadzisz odczyt.", "warning")
        return redirect(url_for("panel.lokal_nowy"))

    formularz = FormularzOdczytu()
    if current_user.ma_role("zarzadca"):
        formularz.lokal_id.choices = [
            (lokal.id, f"{lokal.nazwa} ({lokal.miasto}, {lokal.wlasciciel.login})")
            for lokal in lokale
        ]
    else:
        formularz.lokal_id.choices = [
            (lokal.id, f"{lokal.nazwa} ({lokal.miasto})") for lokal in lokale
        ]

    if formularz.validate_on_submit():
        try:
            odczyt = dodaj_odczyt(
                uzytkownik=current_user,
                lokal_id=formularz.lokal_id.data,
                data_odczytu=formularz.data_odczytu.data,
                medium=formularz.medium.data,
                zuzycie=formularz.zuzycie.data,
                koszt=formularz.koszt.data,
                temperatura_srednia=formularz.temperatura_srednia.data,
            )
        except (BladKonfliktu, BladWalidacji) as exc:
            flash(str(exc), "danger")
            return render_template("panel/odczyt_form.html", formularz=formularz)
        except BrakZasobu:
            flash("Wybrany lokal nie istnieje lub nie masz do niego dostępu.", "danger")
            return redirect(url_for("panel.odczyty_lista"))

        if not formularz.temperatura_srednia.data and odczyt.zrodlo_pogody == ZRODLO_BRAK:
            flash(
                "Dodano odczyt, ale nie udało się pobrać temperatury z Open-Meteo.",
                "warning",
            )
        else:
            flash("Dodano odczyt.", "success")
        return redirect(url_for("panel.odczyty_lista"))

    return render_template("panel/odczyt_form.html", formularz=formularz)


@panel_bp.route("/odczyty/<int:odczyt_id>/usun", methods=["POST"])
@login_required
def odczyt_usun(odczyt_id):
    if odczyt_id <= 0 or odczyt_id > MAKS_INT32:
        abort(404)
    formularz = FormularzUsuniecia()
    if not formularz.validate_on_submit():
        abort(400)
    try:
        usun_odczyt(odczyt_id, current_user)
    except BrakZasobu:
        abort(404)
    flash("Usunięto odczyt.", "info")
    return redirect(url_for("panel.odczyty_lista"))

@panel_bp.route("/import-csv", methods=["GET", "POST"])
@login_required
@wymaga_roli("zarzadca")
def import_csv():
    formularz = FormularzImportuCSV()
    raport = None

    if formularz.validate_on_submit():
        plik = formularz.plik.data
        plik.stream.seek(0)
        try:
            raport = importuj_odczyty_csv(
                plik.stream,
                pobierz_pogode=formularz.pobierz_pogode.data,
            )
        except BladImportu as exc:
            flash(str(exc), "danger")
        else:
            if raport.przyjete == 0 and not raport.odrzucone:
                flash("Plik CSV nie zawierał żadnych wierszy danych.", "warning")
            elif raport.przyjete == 0:
                flash(
                    f"Nie zaimportowano żadnego odczytu (odrzucono wierszy: {len(raport.odrzucone)}).",
                    "danger",
                )
            elif raport.odrzucone or raport.ostrzezenia:
                flash(
                    f"Zaimportowano odczytów: {raport.przyjete}, odrzucono wierszy: {len(raport.odrzucone)}.",
                    "warning",
                )
            else:
                flash(f"Zaimportowano odczytów: {raport.przyjete}.", "success")
            formularz = FormularzImportuCSV(formdata=None)

    return render_template(
        "panel/import_csv.html",
        formularz=formularz,
        raport=raport,
        wymagane_kolumny=WYMAGANE_KOLUMNY,
        dozwolone_kolumny=DOZWOLONE_KOLUMNY,
        maks_wierszy=MAKS_WIERSZY,
    )

def _parsuj_parametry_zestawienia(args, z_komunikatami=True, z_medium=False):
    lokal_wybrany = None
    lokal_raw = args.get("lokal_id", "").strip()
    if lokal_raw:
        try:
            lokal_wybrany = waliduj_int(lokal_raw, "Lokal", 1, MAKS_INT32)
        except BladWalidacji:
            if not z_komunikatami:
                abort(400)
            flash("Niepoprawny parametr lokalu — pokazano wszystkie lokale.", "warning")

    rok_wybrany = None
    rok_raw = args.get("rok", "").strip()
    if rok_raw:
        try:
            rok_wybrany = waliduj_int(rok_raw, "Rok", MIN_ROK, date.today().year)
        except BladWalidacji:
            if not z_komunikatami:
                abort(400)
            flash("Niepoprawny parametr roku — pokazano wszystkie lata.", "warning")

    medium_wybrane = None
    if z_medium:
        medium_raw = args.get("medium", "").strip()
        if medium_raw:
            try:
                medium_wybrane = waliduj_wybor(medium_raw, DOSTEPNE_MEDIA, "Medium")
            except BladWalidacji:
                if not z_komunikatami:
                    abort(400)
                flash("Niepoprawny parametr medium — pokazano wszystkie media.", "warning")

    return lokal_wybrany, rok_wybrany, medium_wybrane


def _wybierz_medium_korelacji(args, z_komunikatami=True):
    medium_raw = args.get("medium", "").strip()
    if not medium_raw:
        return DOSTEPNE_MEDIA[0]
    try:
        return waliduj_wybor(medium_raw, DOSTEPNE_MEDIA, "Medium")
    except BladWalidacji:
        if not z_komunikatami:
            abort(400)
        flash("Niepoprawny parametr medium — ustawiono prąd.", "warning")
        return DOSTEPNE_MEDIA[0]


@panel_bp.route("/analiza", methods=["GET"])
@login_required
def analiza():
    lokale = lista_lokali(current_user)
    lata = dostepne_lata(current_user)
    lokal_wybrany, rok_wybrany, _ = _parsuj_parametry_zestawienia(
        request.args, z_komunikatami=True
    )
    medium_korelacji = _wybierz_medium_korelacji(request.args, z_komunikatami=True)

    rekordy = pobierz_odczyty_rekordy(
        current_user,
        lokal_id=lokal_wybrany,
        rok=rok_wybrany,
    )
    df = zbuduj_dataframe(rekordy)
    miesieczne = statystyki_miesieczne(df)
    media = koszty_wedlug_mediow(df)
    porownanie = porownanie_lokali(df)
    korelacja = oblicz_korelacje(df, medium_korelacji)

    return render_template(
        "panel/analiza.html",
        lokale=lokale,
        lata=lata,
        lokal_wybrany=lokal_wybrany,
        rok_wybrany=rok_wybrany,
        medium_korelacji=medium_korelacji,
        etykiety_mediow=ETYKIETY_MEDIOW,
        miesieczne=miesieczne,
        media=media,
        porownanie=porownanie,
        korelacja=korelacja,
        ma_dane=not df.empty,
    )


@panel_bp.route("/analiza/wykres/<typ>.png", methods=["GET"])
@login_required
def analiza_wykres(typ):
    if typ not in ("koszty", "media", "temperatura"):
        abort(404)

    lokal_wybrany, rok_wybrany, _ = _parsuj_parametry_zestawienia(
        request.args, z_komunikatami=False
    )
    medium_korelacji = (
        _wybierz_medium_korelacji(request.args, z_komunikatami=False)
        if typ == "temperatura"
        else None
    )

    rekordy = pobierz_odczyty_rekordy(
        current_user,
        lokal_id=lokal_wybrany,
        rok=rok_wybrany,
    )
    df = zbuduj_dataframe(rekordy)

    if typ == "koszty":
        tytul = f"Koszty miesięczne — {rok_wybrany} (zł)" if rok_wybrany else "Koszty miesięczne (zł)"
        png = wykres_koszty_miesieczne(df, tytul=tytul)
    elif typ == "media":
        tytul = f"Koszty według mediów — {rok_wybrany} (zł)" if rok_wybrany else "Koszty według mediów (zł)"
        png = wykres_udzial_mediow(df, ETYKIETY_MEDIOW, tytul=tytul)
    else:
        etykieta = ETYKIETY_MEDIOW.get(medium_korelacji, medium_korelacji)
        png = wykres_zuzycie_vs_temperatura(df, medium_korelacji, etykieta)

    if png is None:
        abort(404)

    return Response(
        png,
        mimetype="image/png",
        headers={"Cache-Control": "private, no-store"},
    )


@panel_bp.route("/odczyty/eksport.csv", methods=["GET"])
@login_required
def odczyty_eksport_csv():
    lokal_wybrany, rok_wybrany, medium_wybrane = _parsuj_parametry_zestawienia(
        request.args, z_komunikatami=False, z_medium=True
    )
    rekordy = pobierz_odczyty_rekordy(
        current_user,
        lokal_id=lokal_wybrany,
        medium=medium_wybrane,
        rok=rok_wybrany,
    )
    dane_csv = eksportuj_odczyty_csv(rekordy)

    fragmenty = ["odczyty"]
    if rok_wybrany is not None:
        fragmenty.append(str(rok_wybrany))
    if medium_wybrane is not None:
        fragmenty.append(medium_wybrane)
    if lokal_wybrany is not None:
        fragmenty.append(f"lokal-{lokal_wybrany}")
    nazwa_pliku = "_".join(fragmenty) + ".csv"

    return Response(
        dane_csv,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{nazwa_pliku}"',
            "Cache-Control": "private, no-store",
        },
    )