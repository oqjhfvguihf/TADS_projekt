from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models import Odczyt, Uzytkownik
from app.services import (
    BladKonfliktu,
    BladWalidacji,
    BrakZasobu,
    ZRODLO_ARCHIWUM,
    ZRODLO_BRAK,
    ZRODLO_RECZNE,
    dodaj_lokal,
    dodaj_odczyt,
    dostepne_lata,
    lista_lokali,
    pobierz_lokal,
    pobierz_odczyt,
    podsumowanie_lokali,
    podsumowanie_mediow,
    szukaj_odczytow,
    usun_lokal,
    usun_odczyt,
    waliduj_date,
    waliduj_decimal,
    waliduj_int,
    waliduj_tekst,
    waliduj_wspolrzedne,
    waliduj_wybor,
)
from app.weather_client import BladPogody


def test_waliduj_tekst():
    assert waliduj_tekst("  Mieszkanie   Wilda ", "Nazwa", 80) == "Mieszkanie Wilda"
    with pytest.raises(BladWalidacji):
        waliduj_tekst("   ", "Nazwa", 80)
    with pytest.raises(BladWalidacji):
        waliduj_tekst("a" * 81, "Nazwa", 80)
    with pytest.raises(BladWalidacji):
        waliduj_tekst(123, "Nazwa", 80)


def test_waliduj_wybor_i_int():
    assert waliduj_wybor("  PRAD ", ("prad", "woda"), "Medium") == "prad"
    with pytest.raises(BladWalidacji):
        waliduj_wybor("wegiel", ("prad", "woda"), "Medium")
    assert waliduj_int(" 12 ", "Strona", 1, 100) == 12
    for zla in (True, False, None, "1_0", "0", "101", 12.5):
        with pytest.raises(BladWalidacji):
            waliduj_int(zla, "Strona", 1, 100)


def test_waliduj_decimal():
    assert waliduj_decimal("1 234,50", "Kwota", 2, minimum=Decimal("0")) == Decimal("1234.50")
    for zla in (True, None, "1.234", "1_000", float("nan"), float("inf")):
        with pytest.raises(BladWalidacji):
            waliduj_decimal(zla, "Kwota", 2)
    with pytest.raises(BladWalidacji):
        waliduj_decimal("0", "Pow", 2, scisle_wieksze_od=Decimal("0"))
    with pytest.raises(BladWalidacji):
        waliduj_decimal("-1", "Koszt", 2, minimum=Decimal("0"))


def test_waliduj_wspolrzedne():
    assert waliduj_wspolrzedne(None, None) == (None, None)
    assert waliduj_wspolrzedne("52,40", "16,92") == (52.4, 16.92)
    for szer, dlug in (("52,40", ""), ("", "16,92"), (91, 16), (52, -181)):
        with pytest.raises(BladWalidacji):
            waliduj_wspolrzedne(szer, dlug)


def test_waliduj_date():
    assert waliduj_date("2026-01-15") == date(2026, 1, 15)
    jutro = date.today() + timedelta(days=1)
    for zla in (
        jutro,
        date(1939, 12, 31),
        "2026-13-01",
        "15-01-2026",
        datetime(2026, 1, 15, 12, 0),
    ):
        with pytest.raises(BladWalidacji):
            waliduj_date(zla)


def test_lokale_izolacja_duplikat_i_geokodowanie(app, dane_bazowe, monkeypatch):
    monkeypatch.setattr(
        "app.services.pobierz_wspolrzedne",
        lambda miasto: (51.11, 17.03),
    )
    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        admin = db.session.get(Uzytkownik, dane_bazowe["admin_id"])

        assert [l.id for l in lista_lokali(jan)] == [
            dane_bazowe["garaz_id"],
            dane_bazowe["mieszkanie_id"],
        ]
        assert len(lista_lokali(admin)) == 3
        assert pobierz_lokal(dane_bazowe["biuro_id"], jan) is None
        assert pobierz_lokal(dane_bazowe["mieszkanie_id"], admin) is not None

        with pytest.raises(BladKonfliktu):
            dodaj_lokal(jan, "mieszkanie wilda", "Poznan", "40", "gaz")

        nowy_admin = dodaj_lokal(admin, "Mieszkanie Wilda", "Wroclaw", "45.50", "pompa")
        assert nowy_admin.szerokosc_geo == 51.11
        assert nowy_admin.dlugosc_geo == 17.03

        def blad_pogody(_miasto):
            raise BladPogody("offline")

        monkeypatch.setattr("app.services.pobierz_wspolrzedne", blad_pogody)
        bez_wsp = dodaj_lokal(jan, "Piwnica", "Nieistniejace", "12", "prad")
        assert bez_wsp.szerokosc_geo is None
        assert bez_wsp.dlugosc_geo is None

        with pytest.raises(BrakZasobu):
            usun_lokal(dane_bazowe["biuro_id"], jan)


def test_dodaj_odczyt_pogoda_konflikt_i_kaskada(app, dane_bazowe, monkeypatch):
    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])

        with pytest.raises(BrakZasobu):
            dodaj_odczyt(
                jan,
                dane_bazowe["biuro_id"],
                "2026-01-15",
                "prad",
                "10",
                "15",
                pobierz_pogode=False,
            )

        with pytest.raises(BladWalidacji):
            dodaj_odczyt(
                jan,
                dane_bazowe["mieszkanie_id"],
                "2026-01-15",
                "prad",
                "10",
                "15",
                temperatura_srednia=None,
                zrodlo_pogody=ZRODLO_RECZNE,
            )

        with pytest.raises(BladWalidacji):
            dodaj_odczyt(
                jan,
                dane_bazowe["mieszkanie_id"],
                "2026-01-15",
                "prad",
                "10",
                "15",
                temperatura_srednia="3.00",
                zrodlo_pogody=ZRODLO_BRAK,
            )

        reczny = dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-01-15",
            "prad",
            "100,5",
            "80,25",
            temperatura_srednia="-1,20",
        )
        assert reczny.zrodlo_pogody == ZRODLO_RECZNE
        assert reczny.temperatura_srednia == Decimal("-1.20")

        with pytest.raises(BladKonfliktu):
            dodaj_odczyt(
                jan,
                dane_bazowe["mieszkanie_id"],
                "2026-01-15",
                "prad",
                "50",
                "40",
                pobierz_pogode=False,
            )

        monkeypatch.setattr(
            "app.services.pobierz_temperature_srednia",
            lambda _szer, _dlug, _data: (Decimal("4.50"), ZRODLO_ARCHIWUM),
        )
        z_pogoda = dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-02-15",
            "prad",
            "90",
            "70",
        )
        assert z_pogoda.temperatura_srednia == Decimal("4.50")
        assert z_pogoda.zrodlo_pogody == ZRODLO_ARCHIWUM

        def blad_temp(_szer, _dlug, _data):
            raise BladPogody("timeout")

        monkeypatch.setattr("app.services.pobierz_temperature_srednia", blad_temp)
        fallback = dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-03-15",
            "prad",
            "80",
            "60",
        )
        assert fallback.temperatura_srednia is None
        assert fallback.zrodlo_pogody == ZRODLO_BRAK

        bez_wsp = dodaj_odczyt(
            jan,
            dane_bazowe["garaz_id"],
            "2026-03-15",
            "prad",
            "10",
            "12",
        )
        assert bez_wsp.temperatura_srednia is None
        assert bez_wsp.zrodlo_pogody == ZRODLO_BRAK

        id_z_pogoda = z_pogoda.id
        usun_lokal(dane_bazowe["mieszkanie_id"], jan)
        assert db.session.get(Odczyt, id_z_pogoda) is None


def test_szukaj_odczytow_podsumowania_i_usuwanie(app, dane_bazowe):
    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        admin = db.session.get(Uzytkownik, dane_bazowe["admin_id"])

        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2025-12-15",
            "gaz",
            "30",
            "150",
            temperatura_srednia="0",
        )
        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-01-15",
            "prad",
            "100",
            "80",
            temperatura_srednia="-2",
        )
        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-02-15",
            "prad",
            "50",
            "40",
            temperatura_srednia="4",
        )
        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-02-15",
            "woda",
            "10",
            "120",
            pobierz_pogode=False,
        )
        odczyt_biura = dodaj_odczyt(
            admin,
            dane_bazowe["biuro_id"],
            "2026-01-15",
            "gaz",
            "40",
            "200",
            pobierz_pogode=False,
        )

        assert dostepne_lata(jan) == [2026, 2025]

        strona1 = szukaj_odczytow(jan, sortuj="-koszt", strona=1, na_strone=2)
        assert strona1["razem"] == 4
        assert strona1["stron"] == 2
        assert [o.koszt for o in strona1["dane"]] == [Decimal("150.00"), Decimal("120.00")]

        tylko_prad = szukaj_odczytow(jan, medium="prad", rok=2026)
        assert tylko_prad["razem"] == 2

        with pytest.raises(BladWalidacji):
            szukaj_odczytow(jan, sortuj="nieznane")

        assert len(szukaj_odczytow(admin)["dane"]) == 5
        assert pobierz_odczyt(odczyt_biura.id, jan) is None
        with pytest.raises(BrakZasobu):
            usun_odczyt(odczyt_biura.id, jan)

        media = podsumowanie_mediow(jan, rok=2026)
        assert [w["medium"] for w in media] == ["prad", "woda"]
        assert media[0]["liczba"] == 2
        assert media[0]["suma_zuzycia"] == Decimal("150.000")
        assert media[0]["suma_kosztow"] == Decimal("120.00")
        assert media[0]["srednia_temp"] == Decimal("1.00")
        assert media[1]["srednia_temp"] is None

        lokale = podsumowanie_lokali(jan, rok=2026, medium="prad")
        assert [w["nazwa"] for w in lokale] == ["Garaz", "Mieszkanie Wilda"]
        assert lokale[0]["liczba"] == 0
        assert lokale[0]["suma_kosztow"] == Decimal("0")
        assert lokale[0]["koszt_na_m2"] == Decimal("0.00")
        assert lokale[1]["liczba"] == 2
        assert lokale[1]["suma_zuzycia"] == Decimal("150.000")
        assert lokale[1]["koszt_na_m2"] == Decimal("2.40")

        usun_odczyt(odczyt_biura.id, admin)
        assert pobierz_odczyt(odczyt_biura.id, admin) is None