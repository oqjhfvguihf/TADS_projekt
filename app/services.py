import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import contains_eager, joinedload

from app.extensions import db
from app.models import DOSTEPNE_MEDIA, Lokal, Odczyt, TYPY_OGRZEWANIA, Uzytkownik
from app.weather_client import (
    BladPogody,
    ZRODLO_ARCHIWUM,
    ZRODLO_PROGNOZA,
    pobierz_temperature_srednia,
    pobierz_wspolrzedne,
)

ZRODLO_BRAK = "brak"
ZRODLO_CSV = "csv"
ZRODLO_RECZNE = "reczne"
DOSTEPNE_ZRODLA_POGODY = (
    ZRODLO_ARCHIWUM,
    ZRODLO_PROGNOZA,
    ZRODLO_BRAK,
    ZRODLO_CSV,
    ZRODLO_RECZNE,
)

MIN_ROK = 1940
MAKS_POWIERZCHNIA = Decimal("100000")
MAKS_ZUZYCIE = Decimal("10000000")
MAKS_KOSZT = Decimal("10000000")
MIN_TEMPERATURA = Decimal("-90")
MAKS_TEMPERATURA = Decimal("60")

SORTOWANIE_ODCZYTOW = {
    "data": Odczyt.data.asc(),
    "-data": Odczyt.data.desc(),
    "zuzycie": Odczyt.zuzycie.asc(),
    "-zuzycie": Odczyt.zuzycie.desc(),
    "koszt": Odczyt.koszt.asc(),
    "-koszt": Odczyt.koszt.desc(),
    "medium": Odczyt.medium.asc(),
    "-medium": Odczyt.medium.desc(),
}


class BladWalidacji(ValueError):
    pass


class BladKonfliktu(Exception):
    pass


class BrakZasobu(LookupError):
    pass


def czy_zarzadca(uzytkownik):
    return uzytkownik.ma_role("zarzadca")


def waliduj_tekst(wartosc, nazwa_pola, maks_dlugosc, min_dlugosc=1):
    if not isinstance(wartosc, str):
        raise BladWalidacji(f"{nazwa_pola}: musi być tekstem.")
    tekst = " ".join(wartosc.strip().split())
    if len(tekst) < min_dlugosc:
        raise BladWalidacji(f"{nazwa_pola}: pole jest wymagane.")
    if len(tekst) > maks_dlugosc:
        raise BladWalidacji(f"{nazwa_pola}: maksymalnie {maks_dlugosc} znaków.")
    return tekst


def waliduj_wybor(wartosc, dozwolone, nazwa_pola):
    if not isinstance(wartosc, str):
        raise BladWalidacji(f"{nazwa_pola}: musi być tekstem.")
    oczyszczona = wartosc.strip().lower()
    if oczyszczona not in dozwolone:
        lista = ", ".join(dozwolone)
        raise BladWalidacji(f"{nazwa_pola}: dozwolone wartości to {lista}.")
    return oczyszczona


def waliduj_int(wartosc, nazwa_pola, minimum, maksimum):
    if isinstance(wartosc, bool) or wartosc is None:
        raise BladWalidacji(f"{nazwa_pola}: musi być liczbą całkowitą.")
    if isinstance(wartosc, str):
        tekst = wartosc.strip()
        if not tekst or "_" in tekst:
            raise BladWalidacji(f"{nazwa_pola}: musi być liczbą całkowitą.")
        try:
            liczba = int(tekst)
        except ValueError as exc:
            raise BladWalidacji(f"{nazwa_pola}: musi być liczbą całkowitą.") from exc
    elif isinstance(wartosc, int):
        liczba = wartosc
    else:
        raise BladWalidacji(f"{nazwa_pola}: musi być liczbą całkowitą.")
    if not (minimum <= liczba <= maksimum):
        raise BladWalidacji(f"{nazwa_pola}: dozwolony zakres to {minimum}–{maksimum}.")
    return liczba


def waliduj_decimal(
    wartosc, nazwa_pola, miejsca, minimum=None, scisle_wieksze_od=None, maksimum=None
):
    if isinstance(wartosc, bool) or wartosc is None:
        raise BladWalidacji(f"{nazwa_pola}: pole jest wymagane.")
    if isinstance(wartosc, str):
        tekst = wartosc.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
        if not tekst or "_" in tekst:
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna liczba.")
        try:
            kwota = Decimal(tekst)
        except InvalidOperation as exc:
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna liczba.") from exc
    elif isinstance(wartosc, Decimal):
        kwota = wartosc
    elif isinstance(wartosc, int):
        kwota = Decimal(wartosc)
    elif isinstance(wartosc, float):
        if not math.isfinite(wartosc):
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna liczba.")
        kwota = Decimal(str(wartosc))
    else:
        raise BladWalidacji(f"{nazwa_pola}: niepoprawny typ liczby.")

    if not kwota.is_finite():
        raise BladWalidacji(f"{nazwa_pola}: niepoprawna liczba.")
    if scisle_wieksze_od is not None and kwota <= scisle_wieksze_od:
        raise BladWalidacji(f"{nazwa_pola}: musi być większe niż {scisle_wieksze_od}.")
    if minimum is not None and kwota < minimum:
        raise BladWalidacji(f"{nazwa_pola}: nie może być mniejsze niż {minimum}.")
    if maksimum is not None and kwota > maksimum:
        raise BladWalidacji(f"{nazwa_pola}: nie może przekraczać {maksimum}.")

    jednostka = Decimal(1).scaleb(-miejsca)
    zaokraglona = kwota.quantize(jednostka)
    if kwota != zaokraglona:
        raise BladWalidacji(f"{nazwa_pola}: maksymalnie {miejsca} miejsca po przecinku.")
    return zaokraglona


def _parsuj_wspolrzedna(wartosc, nazwa_pola, minimum, maksimum):
    if wartosc is None:
        return None
    if isinstance(wartosc, bool):
        raise BladWalidacji(f"{nazwa_pola}: niepoprawna wartość.")
    if isinstance(wartosc, str):
        tekst = wartosc.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
        if not tekst:
            return None
        if "_" in tekst:
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna wartość.")
        try:
            liczba = float(tekst)
        except ValueError as exc:
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna wartość.") from exc
    elif isinstance(wartosc, (int, float, Decimal)):
        try:
            liczba = float(wartosc)
        except (ValueError, OverflowError) as exc:
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna wartość.") from exc
    else:
        raise BladWalidacji(f"{nazwa_pola}: niepoprawny typ.")

    if not (math.isfinite(liczba) and minimum <= liczba <= maksimum):
        raise BladWalidacji(f"{nazwa_pola}: dozwolony zakres to {minimum}–{maksimum}.")
    return liczba


def waliduj_wspolrzedne(szerokosc_geo, dlugosc_geo):
    szerokosc = _parsuj_wspolrzedna(szerokosc_geo, "Szerokość geograficzna", -90.0, 90.0)
    dlugosc = _parsuj_wspolrzedna(dlugosc_geo, "Długość geograficzna", -180.0, 180.0)
    if (szerokosc is None) != (dlugosc is None):
        raise BladWalidacji("Podaj obie współrzędne geograficzne albo zostaw oba pola puste.")
    return szerokosc, dlugosc


def waliduj_date(wartosc, nazwa_pola="Data"):
    if isinstance(wartosc, datetime):
        raise BladWalidacji(f"{nazwa_pola}: wymagana jest data bez godziny.")
    if isinstance(wartosc, date):
        wynik = wartosc
    elif isinstance(wartosc, str):
        tekst = wartosc.strip()
        if len(tekst) != 10 or tekst[4] != "-" or tekst[7] != "-":
            raise BladWalidacji(f"{nazwa_pola}: użyj formatu RRRR-MM-DD.")
        try:
            wynik = date.fromisoformat(tekst)
        except ValueError as exc:
            raise BladWalidacji(f"{nazwa_pola}: niepoprawna data.") from exc
    else:
        raise BladWalidacji(f"{nazwa_pola}: niepoprawny typ daty.")

    if wynik.year < MIN_ROK:
        raise BladWalidacji(f"{nazwa_pola}: nie może być wcześniejsza niż {MIN_ROK} rok.")
    if wynik > date.today():
        raise BladWalidacji(f"{nazwa_pola}: nie może być z przyszłości.")
    return wynik


def waliduj_temperature(wartosc):
    if wartosc is None:
        return None
    if isinstance(wartosc, str) and not wartosc.strip():
        return None
    return waliduj_decimal(
        wartosc,
        "Temperatura średnia",
        miejsca=2,
        minimum=MIN_TEMPERATURA,
        maksimum=MAKS_TEMPERATURA,
    )


def waliduj_zrodlo_pogody(wartosc):
    if wartosc is None:
        return None
    if isinstance(wartosc, str) and not wartosc.strip():
        return None
    return waliduj_wybor(wartosc, DOSTEPNE_ZRODLA_POGODY, "Źródło pogody")


def lista_lokali(uzytkownik):
    zapytanie = (
        select(Lokal)
        .options(joinedload(Lokal.wlasciciel))
        .order_by(Lokal.nazwa.asc(), Lokal.id.asc())
    )
    if not czy_zarzadca(uzytkownik):
        zapytanie = zapytanie.where(Lokal.wlasciciel_id == uzytkownik.id)
    return list(db.session.scalars(zapytanie).all())


def pobierz_lokal(lokal_id, uzytkownik):
    zapytanie = (
        select(Lokal)
        .options(joinedload(Lokal.wlasciciel))
        .where(Lokal.id == lokal_id)
    )
    if not czy_zarzadca(uzytkownik):
        zapytanie = zapytanie.where(Lokal.wlasciciel_id == uzytkownik.id)
    return db.session.scalar(zapytanie)


def dodaj_lokal(
    uzytkownik,
    nazwa,
    miasto,
    powierzchnia_m2,
    typ_ogrzewania,
    szerokosc_geo=None,
    dlugosc_geo=None,
    pobierz_wspolrzedne_auto=True,
):
    if not isinstance(uzytkownik, Uzytkownik) or uzytkownik.id is None:
        raise BladWalidacji("Niepoprawny właściciel lokalu.")

    nazwa = waliduj_tekst(nazwa, "Nazwa", 80)
    miasto = waliduj_tekst(miasto, "Miasto", 80)
    powierzchnia = waliduj_decimal(
        powierzchnia_m2,
        "Powierzchnia (m²)",
        miejsca=2,
        scisle_wieksze_od=Decimal("0"),
        maksimum=MAKS_POWIERZCHNIA,
    )
    typ_ogrzewania = waliduj_wybor(typ_ogrzewania, TYPY_OGRZEWANIA, "Typ ogrzewania")
    szerokosc, dlugosc = waliduj_wspolrzedne(szerokosc_geo, dlugosc_geo)

    istniejacy = db.session.scalar(
        select(Lokal.id).where(
            Lokal.wlasciciel_id == uzytkownik.id,
            func.lower(Lokal.nazwa) == nazwa.lower(),
        )
    )
    if istniejacy is not None:
        raise BladKonfliktu(f"Lokal '{nazwa}' już istnieje na tym koncie.")

    if szerokosc is None and pobierz_wspolrzedne_auto:
        try:
            szerokosc, dlugosc = pobierz_wspolrzedne(miasto)
        except BladPogody:
            szerokosc, dlugosc = None, None

    lokal = Lokal(
        nazwa=nazwa,
        miasto=miasto,
        szerokosc_geo=szerokosc,
        dlugosc_geo=dlugosc,
        powierzchnia_m2=powierzchnia,
        typ_ogrzewania=typ_ogrzewania,
        wlasciciel_id=uzytkownik.id,
    )
    db.session.add(lokal)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise BladKonfliktu("Nie udało się zapisać lokalu z powodu konfliktu danych.") from exc
    return lokal


def usun_lokal(lokal_id, uzytkownik):
    lokal = pobierz_lokal(lokal_id, uzytkownik)
    if lokal is None:
        raise BrakZasobu("Nie znaleziono lokalu.")
    db.session.delete(lokal)
    db.session.commit()


def dodaj_odczyt(
    uzytkownik,
    lokal_id,
    data_odczytu,
    medium,
    zuzycie,
    koszt,
    temperatura_srednia=None,
    zrodlo_pogody=None,
    pobierz_pogode=True,
):
    lokal = pobierz_lokal(lokal_id, uzytkownik)
    if lokal is None:
        raise BrakZasobu("Nie znaleziono lokalu.")

    data_odczytu = waliduj_date(data_odczytu)
    medium = waliduj_wybor(medium, DOSTEPNE_MEDIA, "Medium")
    zuzycie = waliduj_decimal(
        zuzycie, "Zużycie", miejsca=3, minimum=Decimal("0"), maksimum=MAKS_ZUZYCIE
    )
    koszt = waliduj_decimal(
        koszt, "Koszt", miejsca=2, minimum=Decimal("0"), maksimum=MAKS_KOSZT
    )
    temperatura = waliduj_temperature(temperatura_srednia)
    zrodlo = waliduj_zrodlo_pogody(zrodlo_pogody)

    if temperatura is None and zrodlo not in (None, ZRODLO_BRAK):
        raise BladWalidacji("Nie można podać źródła pogody bez temperatury.")
    if temperatura is not None and zrodlo == ZRODLO_BRAK:
        raise BladWalidacji("Podano temperaturę, ale źródło oznaczono jako 'brak'.")

    istniejacy = db.session.scalar(
        select(Odczyt.id).where(
            Odczyt.lokal_id == lokal.id,
            Odczyt.data == data_odczytu,
            Odczyt.medium == medium,
        )
    )
    if istniejacy is not None:
        raise BladKonfliktu(
            f"Odczyt dla '{lokal.nazwa}', dnia {data_odczytu.isoformat()} i medium '{medium}' już istnieje."
        )

    if temperatura is None and pobierz_pogode:
        if lokal.szerokosc_geo is not None and lokal.dlugosc_geo is not None:
            try:
                dane_pogody = pobierz_temperature_srednia(
                    lokal.szerokosc_geo, lokal.dlugosc_geo, data_odczytu
                )
            except BladPogody:
                dane_pogody = None
            if dane_pogody is not None:
                temperatura, zrodlo = dane_pogody
            else:
                zrodlo = ZRODLO_BRAK
        else:
            zrodlo = ZRODLO_BRAK
    elif temperatura is None:
        zrodlo = ZRODLO_BRAK
    elif zrodlo is None:
        zrodlo = ZRODLO_RECZNE

    odczyt = Odczyt(
        lokal_id=lokal.id,
        data=data_odczytu,
        medium=medium,
        zuzycie=zuzycie,
        koszt=koszt,
        temperatura_srednia=temperatura,
        zrodlo_pogody=zrodlo,
    )
    db.session.add(odczyt)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise BladKonfliktu("Taki odczyt już istnieje w bazie.") from exc
    return odczyt


def _zastosuj_filtry_odczytow(zapytanie, uzytkownik, lokal_id=None, medium=None, rok=None):
    if not czy_zarzadca(uzytkownik):
        zapytanie = zapytanie.where(Lokal.wlasciciel_id == uzytkownik.id)
    if lokal_id is not None:
        lokal_id = waliduj_int(lokal_id, "Lokal", 1, 2_147_483_647)
        zapytanie = zapytanie.where(Odczyt.lokal_id == lokal_id)
    if medium is not None:
        medium = waliduj_wybor(medium, DOSTEPNE_MEDIA, "Medium")
        zapytanie = zapytanie.where(Odczyt.medium == medium)
    if rok is not None:
        rok = waliduj_int(rok, "Rok", MIN_ROK, date.today().year)
        zapytanie = zapytanie.where(
            Odczyt.data >= date(rok, 1, 1),
            Odczyt.data < date(rok + 1, 1, 1),
        )
    return zapytanie


def szukaj_odczytow(
    uzytkownik, lokal_id=None, medium=None, rok=None, sortuj="-data", strona=1, na_strone=20
):
    strona = waliduj_int(strona, "Strona", 1, 10_000)
    na_strone = waliduj_int(na_strone, "Rozmiar strony", 1, 100)
    if sortuj not in SORTOWANIE_ODCZYTOW:
        dozwolone = ", ".join(SORTOWANIE_ODCZYTOW)
        raise BladWalidacji(f"Sortowanie: dozwolone wartości to {dozwolone}.")

    zapytanie_liczba = _zastosuj_filtry_odczytow(
        select(func.count(Odczyt.id)).select_from(Odczyt).join(Lokal, Odczyt.lokal_id == Lokal.id),
        uzytkownik,
        lokal_id=lokal_id,
        medium=medium,
        rok=rok,
    )
    razem = db.session.scalar(zapytanie_liczba) or 0
    stron = math.ceil(razem / na_strone) if razem else 0

    zapytanie_dane = _zastosuj_filtry_odczytow(
        select(Odczyt).join(Lokal, Odczyt.lokal_id == Lokal.id).options(contains_eager(Odczyt.lokal)),
        uzytkownik,
        lokal_id=lokal_id,
        medium=medium,
        rok=rok,
    )
    zapytanie_dane = (
        zapytanie_dane.order_by(SORTOWANIE_ODCZYTOW[sortuj], Odczyt.id.asc())
        .limit(na_strone)
        .offset((strona - 1) * na_strone)
    )
    rekordy = list(db.session.scalars(zapytanie_dane).all())
    return {
        "dane": rekordy,
        "strona": strona,
        "na_strone": na_strone,
        "razem": razem,
        "stron": stron,
    }


def pobierz_odczyt(odczyt_id, uzytkownik):
    zapytanie = (
        select(Odczyt)
        .join(Lokal, Odczyt.lokal_id == Lokal.id)
        .options(contains_eager(Odczyt.lokal))
        .where(Odczyt.id == odczyt_id)
    )
    if not czy_zarzadca(uzytkownik):
        zapytanie = zapytanie.where(Lokal.wlasciciel_id == uzytkownik.id)
    return db.session.scalar(zapytanie)


def usun_odczyt(odczyt_id, uzytkownik):
    odczyt = pobierz_odczyt(odczyt_id, uzytkownik)
    if odczyt is None:
        raise BrakZasobu("Nie znaleziono odczytu.")
    db.session.delete(odczyt)
    db.session.commit()


def dostepne_lata(uzytkownik):
    zapytanie = (
        select(Odczyt.data)
        .join(Lokal, Odczyt.lokal_id == Lokal.id)
        .distinct()
    )
    if not czy_zarzadca(uzytkownik):
        zapytanie = zapytanie.where(Lokal.wlasciciel_id == uzytkownik.id)
    return sorted({w.year for w in db.session.scalars(zapytanie).all()}, reverse=True)


def podsumowanie_mediow(uzytkownik, lokal_id=None, rok=None):
    zapytanie = _zastosuj_filtry_odczytow(
        select(
            Odczyt.medium,
            func.count(Odczyt.id).label("liczba"),
            func.coalesce(func.sum(Odczyt.zuzycie), Decimal("0")).label("suma_zuzycia"),
            func.coalesce(func.sum(Odczyt.koszt), Decimal("0")).label("suma_kosztow"),
            func.avg(Odczyt.temperatura_srednia).label("srednia_temp"),
        ).join(Lokal, Odczyt.lokal_id == Lokal.id),
        uzytkownik,
        lokal_id=lokal_id,
        rok=rok,
    )
    zapytanie = zapytanie.group_by(Odczyt.medium).order_by(Odczyt.medium.asc())
    wynik = []
    for wiersz in db.session.execute(zapytanie).all():
        srednia_temp = (
            Decimal(str(wiersz.srednia_temp)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if wiersz.srednia_temp is not None
            else None
        )
        wynik.append(
            {
                "medium": wiersz.medium,
                "liczba": wiersz.liczba,
                "suma_zuzycia": wiersz.suma_zuzycia,
                "suma_kosztow": wiersz.suma_kosztow,
                "srednia_temp": srednia_temp,
            }
        )
    return wynik


def podsumowanie_lokali(uzytkownik, rok=None, medium=None):
    warunki_zlaczenia = [Odczyt.lokal_id == Lokal.id]
    if rok is not None:
        rok = waliduj_int(rok, "Rok", MIN_ROK, date.today().year)
        warunki_zlaczenia.append(Odczyt.data >= date(rok, 1, 1))
        warunki_zlaczenia.append(Odczyt.data < date(rok + 1, 1, 1))
    if medium is not None:
        medium = waliduj_wybor(medium, DOSTEPNE_MEDIA, "Medium")
        warunki_zlaczenia.append(Odczyt.medium == medium)

    kolumny = [
        Lokal.id,
        Lokal.nazwa,
        Lokal.miasto,
        Lokal.powierzchnia_m2,
        Lokal.typ_ogrzewania,
        func.count(Odczyt.id).label("liczba"),
        func.coalesce(func.sum(Odczyt.koszt), Decimal("0")).label("suma_kosztow"),
    ]
    if medium is not None:
        kolumny.append(
            func.coalesce(func.sum(Odczyt.zuzycie), Decimal("0")).label("suma_zuzycia")
        )

    zapytanie = (
        select(*kolumny)
        .outerjoin(Odczyt, and_(*warunki_zlaczenia))
        .group_by(
            Lokal.id,
            Lokal.nazwa,
            Lokal.miasto,
            Lokal.powierzchnia_m2,
            Lokal.typ_ogrzewania,
        )
        .order_by(Lokal.nazwa.asc(), Lokal.id.asc())
    )
    if not czy_zarzadca(uzytkownik):
        zapytanie = zapytanie.where(Lokal.wlasciciel_id == uzytkownik.id)

    wynik = []
    for wiersz in db.session.execute(zapytanie).all():
        koszt_na_m2 = (wiersz.suma_kosztow / wiersz.powierzchnia_m2).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        wynik.append(
            {
                "lokal_id": wiersz.id,
                "nazwa": wiersz.nazwa,
                "miasto": wiersz.miasto,
                "powierzchnia_m2": wiersz.powierzchnia_m2,
                "typ_ogrzewania": wiersz.typ_ogrzewania,
                "liczba": wiersz.liczba,
                "suma_zuzycia": wiersz.suma_zuzycia if medium is not None else None,
                "suma_kosztow": wiersz.suma_kosztow,
                "koszt_na_m2": koszt_na_m2,
            }
        )
    return wynik