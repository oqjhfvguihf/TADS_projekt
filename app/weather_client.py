import math
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import requests

URL_GEOKODOWANIE = "https://geocoding-api.open-meteo.com/v1/search"
URL_ARCHIWUM = "https://archive-api.open-meteo.com/v1/archive"
URL_PROGNOZA = "https://api.open-meteo.com/v1/forecast"

ZRODLO_ARCHIWUM = "open-meteo-archive"
ZRODLO_PROGNOZA = "open-meteo-forecast"

TIMEOUT_S = 5
PROG_DNI_PROGNOZA = 14
MIN_ROK_POGODY = 1940
MIN_TEMPERATURA = Decimal("-90")
MAKS_TEMPERATURA = Decimal("60")


class BladPogody(Exception):
    pass


def _sprawdz_wspolrzedne(szerokosc_geo, dlugosc_geo):
    if isinstance(szerokosc_geo, bool) or isinstance(dlugosc_geo, bool):
        raise BladPogody("Niepoprawny typ współrzędnych geograficznych.")
    try:
        szerokosc = float(szerokosc_geo)
        dlugosc = float(dlugosc_geo)
    except (TypeError, ValueError) as exc:
        raise BladPogody("Niepoprawna wartość współrzędnych geograficznych.") from exc
    if not (math.isfinite(szerokosc) and -90.0 <= szerokosc <= 90.0):
        raise BladPogody("Szerokość geograficzna poza zakresem [-90, 90].")
    if not (math.isfinite(dlugosc) and -180.0 <= dlugosc <= 180.0):
        raise BladPogody("Długość geograficzna poza zakresem [-180, 180].")
    return szerokosc, dlugosc


def _wykonaj_get(url, parametry):
    try:
        odpowiedz = requests.get(url, params=parametry, timeout=TIMEOUT_S)
        odpowiedz.raise_for_status()
        dane = odpowiedz.json()
    except requests.RequestException as exc:
        raise BladPogody(f"Błąd połączenia z Open-Meteo: {exc}") from exc
    except ValueError as exc:
        raise BladPogody("Open-Meteo zwróciło niepoprawny format JSON.") from exc
    if not isinstance(dane, dict):
        raise BladPogody("Nieoczekiwana struktura odpowiedzi z Open-Meteo.")
    return dane


def pobierz_wspolrzedne(miasto):
    if not isinstance(miasto, str) or not miasto.strip():
        raise BladPogody("Nazwa miasta nie może być pusta.")
    dane = _wykonaj_get(
        URL_GEOKODOWANIE,
        {"name": miasto.strip(), "count": 5, "language": "pl", "format": "json"},
    )
    wyniki = dane.get("results")
    if not isinstance(wyniki, list) or not wyniki:
        raise BladPogody(f"Nie znaleziono współrzędnych dla miasta: {miasto.strip()}.")
    wybrany = next(
        (w for w in wyniki if isinstance(w, dict) and w.get("country_code") == "PL"),
        wyniki[0],
    )
    if not isinstance(wybrany, dict):
        raise BladPogody("Nieoczekiwana struktura wyniku geokodowania.")
    return _sprawdz_wspolrzedne(wybrany.get("latitude"), wybrany.get("longitude"))


def _pobierz_zakres_z_endpointu(url, szerokosc, dlugosc, data_od, data_do, zrodlo):
    dane = _wykonaj_get(
        url,
        {
            "latitude": szerokosc,
            "longitude": dlugosc,
            "start_date": data_od.isoformat(),
            "end_date": data_do.isoformat(),
            "daily": "temperature_2m_mean",
            "timezone": "Europe/Warsaw",
        },
    )
    sekcja_dzienna = dane.get("daily")
    if not isinstance(sekcja_dzienna, dict):
        raise BladPogody("Odpowiedź pogodowa nie zawiera sekcji 'daily'.")
    daty = sekcja_dzienna.get("time")
    temperatury = sekcja_dzienna.get("temperature_2m_mean")
    if not isinstance(daty, list) or not isinstance(temperatury, list):
        raise BladPogody("Brak wymaganych list 'time' lub 'temperature_2m_mean'.")
    if len(daty) != len(temperatury):
        raise BladPogody("Niespójna długość list dat i temperatur z Open-Meteo.")

    wynik = {}
    for surowa_data, surowa_temp in zip(daty, temperatury):
        if surowa_temp is None:
            continue
        if isinstance(surowa_temp, bool) or not isinstance(surowa_data, str):
            raise BladPogody("Niepoprawny typ danych dziennych z Open-Meteo.")
        try:
            klucz_daty = date.fromisoformat(surowa_data)
            temperatura = Decimal(str(surowa_temp)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        except (ValueError, InvalidOperation) as exc:
            raise BladPogody("Niepoprawna wartość daty lub temperatury z Open-Meteo.") from exc
        if not temperatura.is_finite() or not (MIN_TEMPERATURA <= temperatura <= MAKS_TEMPERATURA):
            raise BladPogody(f"Temperatura spoza dopuszczalnego zakresu: {temperatura}.")
        wynik[klucz_daty] = (temperatura, zrodlo)
    return wynik


def pobierz_temperatury_zakres(szerokosc_geo, dlugosc_geo, data_od, data_do):
    szerokosc, dlugosc = _sprawdz_wspolrzedne(szerokosc_geo, dlugosc_geo)
    if (
        not isinstance(data_od, date)
        or isinstance(data_od, datetime)
        or not isinstance(data_do, date)
        or isinstance(data_do, datetime)
    ):
        raise BladPogody("Daty zapytania muszą być obiektami typu date.")
    if data_od.year < MIN_ROK_POGODY:
        raise BladPogody(f"Brak danych pogodowych sprzed {MIN_ROK_POGODY} roku.")
    if data_od > data_do:
        raise BladPogody("Data początkowa nie może być późniejsza niż końcowa.")
    if data_do > date.today():
        raise BladPogody("Nie można pobierać historycznej pogody dla daty z przyszłości.")

    granica = date.today() - timedelta(days=PROG_DNI_PROGNOZA)
    wynik = {}
    if data_od <= granica:
        wynik.update(
            _pobierz_zakres_z_endpointu(
                URL_ARCHIWUM, szerokosc, dlugosc, data_od, min(data_do, granica), ZRODLO_ARCHIWUM
            )
        )
    if data_do > granica:
        wynik.update(
            _pobierz_zakres_z_endpointu(
                URL_PROGNOZA,
                szerokosc,
                dlugosc,
                max(data_od, granica + timedelta(days=1)),
                data_do,
                ZRODLO_PROGNOZA,
            )
        )
    return wynik


def pobierz_temperature_srednia(szerokosc_geo, dlugosc_geo, data_odczytu):
    wynik = pobierz_temperatury_zakres(szerokosc_geo, dlugosc_geo, data_odczytu, data_odczytu)
    return wynik.get(data_odczytu)