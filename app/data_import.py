import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import DOSTEPNE_MEDIA, Lokal, Odczyt, Uzytkownik
from app.services import (
    BladWalidacji,
    MAKS_KOSZT,
    MAKS_ZUZYCIE,
    ZRODLO_BRAK,
    ZRODLO_CSV,
    waliduj_date,
    waliduj_decimal,
    waliduj_temperature,
    waliduj_wybor,
)
from app.weather_client import BladPogody, pobierz_temperatury_zakres

WYMAGANE_KOLUMNY = ("wlasciciel", "lokal", "data", "medium", "zuzycie", "koszt")
DOZWOLONE_KOLUMNY = WYMAGANE_KOLUMNY + ("temperatura_srednia",)
MAKS_ROZMIAR_PLIKU = 2 * 1024 * 1024
MAKS_WIERSZY = 2000


class BladImportu(Exception):
    pass


@dataclass
class RaportImportu:
    przyjete: int
    odrzucone: list[dict] = field(default_factory=list)
    ostrzezenia: list[str] = field(default_factory=list)


def _odczytaj_tekst_csv(zrodlo):
    if isinstance(zrodlo, (str, Path)):
        sciezka = Path(zrodlo)
        if not sciezka.is_file():
            raise BladImportu(f"Nie znaleziono pliku: {sciezka}")
        surowe = sciezka.read_bytes()
    else:
        surowe = zrodlo.read(MAKS_ROZMIAR_PLIKU + 1)
        if isinstance(surowe, str):
            surowe = surowe.encode("utf-8")

    if len(surowe) > MAKS_ROZMIAR_PLIKU:
        raise BladImportu("Plik CSV przekracza dozwolony rozmiar 2 MB.")
    if not surowe:
        raise BladImportu("Plik CSV jest pusty.")
    try:
        return surowe.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BladImportu("Plik CSV musi być zapisany w kodowaniu UTF-8.") from exc


def _wykryj_separator(tekst):
    pierwsza_linia = tekst.splitlines()[0] if tekst.splitlines() else ""
    return ";" if pierwsza_linia.count(";") >= pierwsza_linia.count(",") else ","


def _waliduj_naglowki(naglowki_surowe):
    if not naglowki_surowe:
        raise BladImportu("Brak wiersza nagłówkowego w pliku CSV.")
    naglowki = [k.strip().lower() for k in naglowki_surowe]
    if any(not k for k in naglowki):
        raise BladImportu("Nagłówek CSV zawiera pustą nazwę kolumny.")
    if len(set(naglowki)) != len(naglowki):
        raise BladImportu("Nagłówek CSV zawiera zduplikowane nazwy kolumn.")
    brakujace = [k for k in WYMAGANE_KOLUMNY if k not in naglowki]
    if brakujace:
        raise BladImportu(f"Brak wymaganych kolumn: {', '.join(brakujace)}.")
    nieznane = [k for k in naglowki if k not in DOZWOLONE_KOLUMNY]
    if nieznane:
        raise BladImportu(f"Nieznane kolumny w pliku CSV: {', '.join(nieznane)}.")
    return naglowki


def _mapa_lokali():
    zapytanie = select(Uzytkownik.login, Lokal).join(
        Lokal, Lokal.wlasciciel_id == Uzytkownik.id
    )
    return {
        (login, lokal.nazwa.lower()): lokal
        for login, lokal in db.session.execute(zapytanie).all()
    }


def _istniejace_klucze(lokale_map):
    if not lokale_map:
        return set()
    id_lokali = {lokal.id for lokal in lokale_map.values()}
    return set(
        db.session.execute(
            select(Odczyt.lokal_id, Odczyt.data, Odczyt.medium).where(
                Odczyt.lokal_id.in_(id_lokali)
            )
        ).all()
    )


def _uzupelnij_pogode(wiersze_przyjete, ostrzezenia):
    do_pobrania = {}
    brak_wspolrzednych = set()
    for pozycja in wiersze_przyjete:
        if pozycja["temperatura_srednia"] is not None:
            continue
        lokal = pozycja["lokal"]
        if lokal.szerokosc_geo is None or lokal.dlugosc_geo is None:
            pozycja["zrodlo_pogody"] = ZRODLO_BRAK
            brak_wspolrzednych.add(lokal.nazwa)
            continue
        do_pobrania.setdefault(lokal.id, []).append(pozycja)

    for nazwa in sorted(brak_wspolrzednych):
        ostrzezenia.append(
            f"Lokal '{nazwa}' nie ma współrzędnych — zapisano odczyty bez temperatury."
        )

    for pozycje in do_pobrania.values():
        lokal = pozycje[0]["lokal"]
        daty = [p["data"] for p in pozycje]
        try:
            pogoda = pobierz_temperatury_zakres(
                lokal.szerokosc_geo, lokal.dlugosc_geo, min(daty), max(daty)
            )
        except BladPogody as exc:
            ostrzezenia.append(
                f"Nie udało się pobrać pogody dla lokalu '{lokal.nazwa}': {exc}"
            )
            for p in pozycje:
                p["zrodlo_pogody"] = ZRODLO_BRAK
            continue

        brakujace_dni = 0
        for p in pozycje:
            wynik = pogoda.get(p["data"])
            if wynik is None:
                p["zrodlo_pogody"] = ZRODLO_BRAK
                brakujace_dni += 1
            else:
                p["temperatura_srednia"], p["zrodlo_pogody"] = wynik
        if brakujace_dni:
            ostrzezenia.append(
                f"Lokal '{lokal.nazwa}': brak temperatury z Open-Meteo dla {brakujace_dni} odczytów."
            )


def importuj_odczyty_csv(zrodlo, pobierz_pogode=True):
    tekst = _odczytaj_tekst_csv(zrodlo)
    separator = _wykryj_separator(tekst)
    bufor = io.StringIO(tekst, newline="")
    reader = csv.DictReader(bufor, delimiter=separator, restkey="__nadmiar__", restval=None)

    try:
        naglowki = _waliduj_naglowki(reader.fieldnames)
        reader.fieldnames = naglowki

        lokale_map = _mapa_lokali()
        istniejace = _istniejace_klucze(lokale_map)
        widziane_w_pliku = set()
        wiersze_przyjete = []
        odrzucone = []
        ostrzezenia = []

        for nr_wiersza, wiersz in enumerate(reader, start=2):
            if nr_wiersza - 1 > MAKS_WIERSZY:
                raise BladImportu(f"Plik przekracza limit {MAKS_WIERSZY} wierszy danych.")
            if "__nadmiar__" in wiersz:
                odrzucone.append({"wiersz": nr_wiersza, "powod": "Za dużo kolumn w wierszu."})
                continue
            if any(wiersz.get(k) is None for k in naglowki):
                odrzucone.append({"wiersz": nr_wiersza, "powod": "Za mało kolumn w wierszu."})
                continue

            login_wlasciciela = wiersz["wlasciciel"].strip()
            nazwa_lokalu = " ".join(wiersz["lokal"].strip().split())
            lokal = lokale_map.get((login_wlasciciela, nazwa_lokalu.lower()))
            if lokal is None:
                odrzucone.append(
                    {
                        "wiersz": nr_wiersza,
                        "powod": f"Nie znaleziono lokalu '{nazwa_lokalu}' dla użytkownika '{login_wlasciciela}'.",
                    }
                )
                continue

            try:
                data_odczytu = waliduj_date(wiersz["data"])
                medium = waliduj_wybor(wiersz["medium"], DOSTEPNE_MEDIA, "Medium")
                zuzycie = waliduj_decimal(
                    wiersz["zuzycie"], "Zużycie", 3, minimum=0, maksimum=MAKS_ZUZYCIE
                )
                koszt = waliduj_decimal(
                    wiersz["koszt"], "Koszt", 2, minimum=0, maksimum=MAKS_KOSZT
                )
                temperatura = waliduj_temperature(wiersz.get("temperatura_srednia"))
            except BladWalidacji as exc:
                odrzucone.append({"wiersz": nr_wiersza, "powod": str(exc)})
                continue

            klucz = (lokal.id, data_odczytu, medium)
            if klucz in widziane_w_pliku:
                odrzucone.append({"wiersz": nr_wiersza, "powod": "Duplikat w pliku CSV."})
                continue
            if klucz in istniejace:
                odrzucone.append({"wiersz": nr_wiersza, "powod": "Odczyt już istnieje w bazie."})
                continue

            widziane_w_pliku.add(klucz)
            zrodlo_pogody = ZRODLO_CSV if temperatura is not None else ZRODLO_BRAK
            wiersze_przyjete.append(
                {
                    "lokal": lokal,
                    "data": data_odczytu,
                    "medium": medium,
                    "zuzycie": zuzycie,
                    "koszt": koszt,
                    "temperatura_srednia": temperatura,
                    "zrodlo_pogody": zrodlo_pogody,
                }
            )
    except csv.Error as exc:
        raise BladImportu(f"Błąd składni pliku CSV: {exc}") from exc

    if not wiersze_przyjete:
        return RaportImportu(przyjete=0, odrzucone=odrzucone, ostrzezenia=ostrzezenia)

    if pobierz_pogode:
        _uzupelnij_pogode(wiersze_przyjete, ostrzezenia)

    obiekty = [
        Odczyt(
            lokal_id=p["lokal"].id,
            data=p["data"],
            medium=p["medium"],
            zuzycie=p["zuzycie"],
            koszt=p["koszt"],
            temperatura_srednia=p["temperatura_srednia"],
            zrodlo_pogody=p["zrodlo_pogody"],
        )
        for p in wiersze_przyjete
    ]
    db.session.add_all(obiekty)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise BladImportu("Zapis przerwany z powodu konfliktu w bazie danych.") from exc

    return RaportImportu(
        przyjete=len(obiekty),
        odrzucone=odrzucone,
        ostrzezenia=ostrzezenia,
    )