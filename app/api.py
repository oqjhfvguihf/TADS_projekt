import hashlib
import hmac
import secrets
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import DOSTEPNE_MEDIA, Uzytkownik
from app.services import (
    BladKonfliktu,
    BladWalidacji,
    BrakZasobu,
    MIN_ROK,
    dodaj_lokal,
    dodaj_odczyt,
    lista_lokali,
    pobierz_lokal,
    pobierz_odczyt,
    podsumowanie_lokali,
    podsumowanie_mediow,
    szukaj_odczytow,
    usun_lokal,
    usun_odczyt,
    waliduj_int,
    waliduj_wybor,
)
from datetime import date
from decimal import Decimal


api_bp = Blueprint("api", __name__, url_prefix="/api/v1")

MAKS_INT32 = 2_147_483_647
SALT_TOKENU = "api-v1-token"
FIKCYJNY_HASH = generate_password_hash(secrets.token_urlsafe(32))
DOZWOLONE_POLA_LOKALU = {
    "nazwa",
    "miasto",
    "powierzchnia_m2",
    "typ_ogrzewania",
    "szerokosc_geo",
    "dlugosc_geo",
}

DOZWOLONE_POLA_ODCZYTU = {
    "lokal_id",
    "data",
    "medium",
    "zuzycie",
    "koszt",
    "temperatura_srednia",
    "zrodlo_pogody",
}

def _blad(kod, opis):
    return jsonify({"blad": opis, "kod": kod}), kod


def _blad_401(opis):
    odpowiedz = jsonify({"blad": opis, "kod": 401})
    odpowiedz.headers["WWW-Authenticate"] = "Bearer"
    return odpowiedz, 401


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=SALT_TOKENU)


def _odcisk_hasla(skrot_hasla):
    return hashlib.sha256(skrot_hasla.encode("utf-8")).hexdigest()[:16]


def wystaw_token(uzytkownik):
    ladunek = {
        "uid": uzytkownik.id,
        "ver": _odcisk_hasla(uzytkownik.skrot_hasla),
    }
    token = _serializer().dumps(ladunek)
    return token, current_app.config["API_TOKEN_WAZNOSC_S"]


def _wyciagnij_token():
    naglowek = request.headers.get("Authorization", "")
    czesci = naglowek.split()
    if len(czesci) != 2 or czesci[0].lower() != "bearer":
        return None
    token = czesci[1]
    if not token or len(token) > 2048:
        return None
    return token


def odczytaj_token(token):
    try:
        dane = _serializer().loads(
            token, max_age=current_app.config["API_TOKEN_WAZNOSC_S"]
        )
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(dane, dict):
        return None
    uid = dane.get("uid")
    ver = dane.get("ver")
    if isinstance(uid, bool) or not isinstance(uid, int) or not (0 < uid <= MAKS_INT32):
        return None
    if not isinstance(ver, str) or not ver:
        return None
    uzytkownik = db.session.get(Uzytkownik, uid)
    if uzytkownik is None or not uzytkownik.aktywne:
        return None
    oczekiwany = _odcisk_hasla(uzytkownik.skrot_hasla)
    if not hmac.compare_digest(ver.encode("utf-8"), oczekiwany.encode("utf-8")):
        return None
    return uzytkownik


def wymaga_tokenu(funkcja):
    @wraps(funkcja)
    def opakowana(*args, **kwargs):
        token = _wyciagnij_token()
        if token is None:
            return _blad_401("Brak lub niepoprawny nagłówek Authorization: Bearer.")
        uzytkownik = odczytaj_token(token)
        if uzytkownik is None:
            return _blad_401("Token jest nieprawidłowy lub wygasł.")
        g.uzytkownik_api = uzytkownik
        return funkcja(*args, **kwargs)

    return opakowana


def _wczytaj_json():
    dane = request.get_json(silent=True)
    if not isinstance(dane, dict):
        return None, _blad(400, "Wymagany poprawny obiekt JSON (Content-Type: application/json).")
    return dane, None


def _lokal_do_dict(lokal, wlasciciel_login=None):
    return {
        "id": lokal.id,
        "nazwa": lokal.nazwa,
        "miasto": lokal.miasto,
        "powierzchnia_m2": str(lokal.powierzchnia_m2),
        "typ_ogrzewania": lokal.typ_ogrzewania,
        "szerokosc_geo": lokal.szerokosc_geo,
        "dlugosc_geo": lokal.dlugosc_geo,
        "wlasciciel": wlasciciel_login if wlasciciel_login is not None else lokal.wlasciciel.login,
        "utworzono": lokal.utworzono.isoformat() if lokal.utworzono else None,
    }


@api_bp.after_request
def blokuj_cache_api(odpowiedz):
    odpowiedz.headers.setdefault("Cache-Control", "no-store")
    return odpowiedz


@api_bp.route("/token", methods=["POST"])
def utworz_token():
    dane, blad = _wczytaj_json()
    if blad is not None:
        return blad

    login = dane.get("login")
    haslo = dane.get("haslo")
    if not isinstance(login, str) or not isinstance(haslo, str):
        return _blad(400, "Pola 'login' i 'haslo' są wymagane i muszą być tekstem.")

    login = login.strip()
    if not login or not haslo:
        return _blad(400, "Pola 'login' i 'haslo' są wymagane.")
    if len(login) > 60 or len(haslo) > 1024:
        return _blad_401("Nieprawidłowy login lub hasło.")

    uzytkownik = db.session.scalar(
        select(Uzytkownik).where(Uzytkownik.login == login)
    )
    haslo_poprawne = (
        uzytkownik.sprawdz_haslo(haslo)
        if uzytkownik is not None
        else check_password_hash(FIKCYJNY_HASH, haslo)
    )
    if uzytkownik is None or not uzytkownik.aktywne or not haslo_poprawne:
        return _blad_401("Nieprawidłowy login lub hasło.")

    token, waznosc = wystaw_token(uzytkownik)
    return (
        jsonify(
            {
                "token": token,
                "typ": "Bearer",
                "waznosc_s": waznosc,
                "uzytkownik": {
                    "id": uzytkownik.id,
                    "login": uzytkownik.login,
                    "rola": uzytkownik.rola,
                },
            }
        ),
        200,
    )


@api_bp.route("/lokale", methods=["GET"])
@wymaga_tokenu
def lokale_lista():
    lokale = lista_lokali(g.uzytkownik_api)
    return jsonify({"dane": [_lokal_do_dict(lokal) for lokal in lokale]}), 200


@api_bp.route("/lokale/<int:lokal_id>", methods=["GET"])
@wymaga_tokenu
def lokal_szczegoly(lokal_id):
    if lokal_id <= 0 or lokal_id > MAKS_INT32:
        return _blad(404, "Nie znaleziono lokalu.")
    lokal = pobierz_lokal(lokal_id, g.uzytkownik_api)
    if lokal is None:
        return _blad(404, "Nie znaleziono lokalu.")
    return jsonify(_lokal_do_dict(lokal)), 200


@api_bp.route("/lokale", methods=["POST"])
@wymaga_tokenu
def lokal_utworz():
    dane, blad = _wczytaj_json()
    if blad is not None:
        return blad

    nieznane = sorted(set(dane) - DOZWOLONE_POLA_LOKALU)
    if nieznane:
        return _blad(400, f"Nieznane pola: {', '.join(nieznane)}.")

    try:
        lokal = dodaj_lokal(
            uzytkownik=g.uzytkownik_api,
            nazwa=dane.get("nazwa"),
            miasto=dane.get("miasto"),
            powierzchnia_m2=dane.get("powierzchnia_m2"),
            typ_ogrzewania=dane.get("typ_ogrzewania"),
            szerokosc_geo=dane.get("szerokosc_geo"),
            dlugosc_geo=dane.get("dlugosc_geo"),
        )
    except BladWalidacji as exc:
        return _blad(400, str(exc))
    except BladKonfliktu as exc:
        return _blad(409, str(exc))

    odpowiedz = jsonify(_lokal_do_dict(lokal, wlasciciel_login=g.uzytkownik_api.login))
    odpowiedz.headers["Location"] = url_for("api.lokal_szczegoly", lokal_id=lokal.id)
    return odpowiedz, 201


@api_bp.route("/lokale/<int:lokal_id>", methods=["DELETE"])
@wymaga_tokenu
def lokal_usun(lokal_id):
    if lokal_id <= 0 or lokal_id > MAKS_INT32:
        return _blad(404, "Nie znaleziono lokalu.")
    try:
        usun_lokal(lokal_id, g.uzytkownik_api)
    except BrakZasobu:
        return _blad(404, "Nie znaleziono lokalu.")
    return "", 204


def _opcjonalny_parametr(nazwa):
    wartosc = request.args.get(nazwa)
    if wartosc is None:
        return None
    oczyszczona = wartosc.strip()
    return oczyszczona if oczyszczona else None


def _odczyt_do_dict(odczyt):
    return {
        "id": odczyt.id,
        "lokal_id": odczyt.lokal_id,
        "lokal": odczyt.lokal.nazwa,
        "data": odczyt.data.isoformat(),
        "medium": odczyt.medium,
        "zuzycie": str(odczyt.zuzycie),
        "koszt": str(odczyt.koszt),
        "temperatura_srednia": (
            str(odczyt.temperatura_srednia)
            if odczyt.temperatura_srednia is not None
            else None
        ),
        "zrodlo_pogody": odczyt.zrodlo_pogody,
        "utworzono": odczyt.utworzono.isoformat() if odczyt.utworzono else None,
    }


@api_bp.route("/odczyty", methods=["GET"])
@wymaga_tokenu
def odczyty_lista():
    sortuj = _opcjonalny_parametr("sortuj") or "-data"
    strona = _opcjonalny_parametr("strona") or 1
    na_strone = _opcjonalny_parametr("na_strone") or 20

    try:
        wynik = szukaj_odczytow(
            uzytkownik=g.uzytkownik_api,
            lokal_id=_opcjonalny_parametr("lokal_id"),
            medium=_opcjonalny_parametr("medium"),
            rok=_opcjonalny_parametr("rok"),
            sortuj=sortuj,
            strona=strona,
            na_strone=na_strone,
        )
    except BladWalidacji as exc:
        return _blad(400, str(exc))

    return (
        jsonify(
            {
                "dane": [_odczyt_do_dict(o) for o in wynik["dane"]],
                "strona": wynik["strona"],
                "na_strone": wynik["na_strone"],
                "razem": wynik["razem"],
                "stron": wynik["stron"],
            }
        ),
        200,
    )


@api_bp.route("/odczyty/<int:odczyt_id>", methods=["GET"])
@wymaga_tokenu
def odczyt_szczegoly(odczyt_id):
    if odczyt_id <= 0 or odczyt_id > MAKS_INT32:
        return _blad(404, "Nie znaleziono odczytu.")
    odczyt = pobierz_odczyt(odczyt_id, g.uzytkownik_api)
    if odczyt is None:
        return _blad(404, "Nie znaleziono odczytu.")
    return jsonify(_odczyt_do_dict(odczyt)), 200


@api_bp.route("/odczyty", methods=["POST"])
@wymaga_tokenu
def odczyt_utworz():
    dane, blad = _wczytaj_json()
    if blad is not None:
        return blad

    nieznane = sorted(set(dane) - DOZWOLONE_POLA_ODCZYTU)
    if nieznane:
        return _blad(400, f"Nieznane pola: {', '.join(nieznane)}.")

    try:
        lokal_id = waliduj_int(dane.get("lokal_id"), "Lokal", 1, MAKS_INT32)
        odczyt = dodaj_odczyt(
            uzytkownik=g.uzytkownik_api,
            lokal_id=lokal_id,
            data_odczytu=dane.get("data"),
            medium=dane.get("medium"),
            zuzycie=dane.get("zuzycie"),
            koszt=dane.get("koszt"),
            temperatura_srednia=dane.get("temperatura_srednia"),
            zrodlo_pogody=dane.get("zrodlo_pogody"),
        )
    except BladWalidacji as exc:
        return _blad(400, str(exc))
    except BrakZasobu as exc:
        return _blad(404, str(exc))
    except BladKonfliktu as exc:
        return _blad(409, str(exc))

    odpowiedz = jsonify(_odczyt_do_dict(odczyt))
    odpowiedz.headers["Location"] = url_for("api.odczyt_szczegoly", odczyt_id=odczyt.id)
    return odpowiedz, 201


@api_bp.route("/odczyty/<int:odczyt_id>", methods=["DELETE"])
@wymaga_tokenu
def odczyt_usun(odczyt_id):
    if odczyt_id <= 0 or odczyt_id > MAKS_INT32:
        return _blad(404, "Nie znaleziono odczytu.")
    try:
        usun_odczyt(odczyt_id, g.uzytkownik_api)
    except BrakZasobu:
        return _blad(404, "Nie znaleziono odczytu.")
    return "", 204


@api_bp.route("/podsumowanie", methods=["GET"])
@wymaga_tokenu
def podsumowanie():
    lokal_raw = _opcjonalny_parametr("lokal_id")
    medium_raw = _opcjonalny_parametr("medium")
    rok_raw = _opcjonalny_parametr("rok")

    try:
        lokal_id = (
            waliduj_int(lokal_raw, "Lokal", 1, MAKS_INT32)
            if lokal_raw is not None
            else None
        )
        medium = (
            waliduj_wybor(medium_raw, DOSTEPNE_MEDIA, "Medium")
            if medium_raw is not None
            else None
        )
        rok = (
            waliduj_int(rok_raw, "Rok", MIN_ROK, date.today().year)
            if rok_raw is not None
            else None
        )
        media = podsumowanie_mediow(g.uzytkownik_api, lokal_id=lokal_id, rok=rok)
        lokale = podsumowanie_lokali(g.uzytkownik_api, rok=rok, medium=medium)
    except BladWalidacji as exc:
        return _blad(400, str(exc))

    if lokal_id is not None:
        lokale = [w for w in lokale if w["lokal_id"] == lokal_id]
    if medium is not None:
        media = [w for w in media if w["medium"] == medium]

    suma_kosztow = sum((w["suma_kosztow"] for w in media), Decimal("0.00"))
    liczba_odczytow = sum(w["liczba"] for w in media)

    return (
        jsonify(
            {
                "filtry": {
                    "rok": rok,
                    "lokal_id": lokal_id,
                    "medium": medium,
                },
                "suma_kosztow": str(suma_kosztow),
                "liczba_odczytow": liczba_odczytow,
                "media": [
                    {
                        "medium": w["medium"],
                        "liczba": w["liczba"],
                        "suma_zuzycia": str(w["suma_zuzycia"]),
                        "suma_kosztow": str(w["suma_kosztow"]),
                        "srednia_temp": (
                            str(w["srednia_temp"])
                            if w["srednia_temp"] is not None
                            else None
                        ),
                    }
                    for w in media
                ],
                "lokale": [
                    {
                        "lokal_id": w["lokal_id"],
                        "nazwa": w["nazwa"],
                        "miasto": w["miasto"],
                        "powierzchnia_m2": str(w["powierzchnia_m2"]),
                        "typ_ogrzewania": w["typ_ogrzewania"],
                        "liczba": w["liczba"],
                        "suma_zuzycia": (
                            str(w["suma_zuzycia"])
                            if w["suma_zuzycia"] is not None
                            else None
                        ),
                        "suma_kosztow": str(w["suma_kosztow"]),
                        "koszt_na_m2": str(w["koszt_na_m2"]),
                    }
                    for w in lokale
                ],
            }
        ),
        200,
    )