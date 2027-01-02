import io
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.analysis import (
    KOLUMNY_EKSPORTU_CSV,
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
from app.data_import import (
    BladImportu,
    MAKS_ROZMIAR_PLIKU,
    MAKS_WIERSZY,
    importuj_odczyty_csv,
)
from app.extensions import db
from app.models import Odczyt, Uzytkownik
from app.services import ZRODLO_ARCHIWUM, ZRODLO_BRAK, ZRODLO_CSV, dodaj_odczyt
from app.weather_client import BladPogody

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
ETYKIETY = {"prad": "Prąd", "woda": "Woda", "gaz": "Gaz", "ogrzewanie": "Ogrzewanie"}


def test_import_duplikaty_bledne_wiersze_i_sciezka(app, dane_bazowe, tmp_path):
    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-01-10",
            "prad",
            "100",
            "80",
            temperatura_srednia="1.00",
        )

        tresc = (
            "wlasciciel;lokal;data;medium;zuzycie;koszt;temperatura_srednia\n"
            "jan;Mieszkanie Wilda;2026-01-10;prad;100;80;1,0\n"
            "jan;Mieszkanie Wilda;2026-01-11;prad;50,5;40,25;2,5\n"
            "jan;mieszkanie wilda;2026-01-11;prad;10;10;2,5\n"
            "jan;Nieznany;2026-01-12;prad;10;10;\n"
            "jan;Mieszkanie Wilda;2099-01-01;prad;10;10;\n"
            "jan;Mieszkanie Wilda;2026-01-13;prad;10;10;;nadmiar\n"
            "jan;Mieszkanie Wilda;2026-01-14\n"
        )
        plik = tmp_path / "odczyty.csv"
        plik.write_text(tresc, encoding="utf-8-sig")

        raport = importuj_odczyty_csv(plik, pobierz_pogode=False)
        assert raport.przyjete == 1
        assert [p["wiersz"] for p in raport.odrzucone] == [2, 4, 5, 6, 7, 8]

        dodany = db.session.scalar(
            select(Odczyt).where(Odczyt.data == date(2026, 1, 11))
        )
        assert dodany is not None
        assert dodany.zuzycie == Decimal("50.500")
        assert dodany.koszt == Decimal("40.25")
        assert dodany.temperatura_srednia == Decimal("2.50")
        assert dodany.zrodlo_pogody == ZRODLO_CSV


def test_import_bledy_naglowka_i_limitow(app, dane_bazowe, tmp_path):
    wiersze_za_duzo = "wlasciciel;lokal;data;medium;zuzycie;koszt\n" + (
        "jan;Nieznany;2026-01-01;prad;1;1\n" * (MAKS_WIERSZY + 1)
    )
    przypadki = (
        io.BytesIO(b""),
        io.BytesIO(b"\xff\xfe"),
        io.BytesIO(b"wlasciciel;lokal;data;medium;zuzycie\n"),
        io.BytesIO(b"wlasciciel;lokal;data;medium;zuzycie;koszt;extra\n"),
        io.BytesIO(b"wlasciciel;lokal;data;medium;zuzycie;koszt;koszt\n"),
        io.BytesIO(b"wlasciciel;lokal;data;medium;zuzycie;koszt;\n"),
        io.BytesIO(b"a" * (MAKS_ROZMIAR_PLIKU + 1)),
        io.BytesIO(wiersze_za_duzo.encode("utf-8")),
        tmp_path / "brak.csv",
    )
    with app.app_context():
        for zrodlo in przypadki:
            with pytest.raises(BladImportu):
                importuj_odczyty_csv(zrodlo, pobierz_pogode=False)


def test_import_pogoda_ostrzezenia_i_blad_api(app, dane_bazowe, monkeypatch):
    monkeypatch.setattr(
        "app.data_import.pobierz_temperatury_zakres",
        lambda _szer, _dlug, _od, _do: {
            date(2026, 2, 1): (Decimal("3.20"), ZRODLO_ARCHIWUM),
        },
    )
    csv_przecinek = (
        "wlasciciel,lokal,data,medium,zuzycie,koszt,temperatura_srednia\n"
        "jan,Mieszkanie Wilda,2026-02-01,prad,10,15,\n"
        "jan,Mieszkanie Wilda,2026-02-02,prad,12,18,\n"
        "jan,Garaz,2026-02-01,prad,5,7,\n"
    ).encode("utf-8")

    with app.app_context():
        raport = importuj_odczyty_csv(io.BytesIO(csv_przecinek), pobierz_pogode=True)
        assert raport.przyjete == 3
        assert raport.odrzucone == []
        assert len(raport.ostrzezenia) == 2

        o1 = db.session.scalar(
            select(Odczyt).where(
                Odczyt.lokal_id == dane_bazowe["mieszkanie_id"],
                Odczyt.data == date(2026, 2, 1),
            )
        )
        o2 = db.session.scalar(
            select(Odczyt).where(
                Odczyt.lokal_id == dane_bazowe["mieszkanie_id"],
                Odczyt.data == date(2026, 2, 2),
            )
        )
        o3 = db.session.scalar(
            select(Odczyt).where(Odczyt.lokal_id == dane_bazowe["garaz_id"])
        )
        assert o1.temperatura_srednia == Decimal("3.20")
        assert o1.zrodlo_pogody == ZRODLO_ARCHIWUM
        assert o2.temperatura_srednia is None and o2.zrodlo_pogody == ZRODLO_BRAK
        assert o3.temperatura_srednia is None and o3.zrodlo_pogody == ZRODLO_BRAK

        def blad_zakresu(_szer, _dlug, _od, _do):
            raise BladPogody("timeout")

        monkeypatch.setattr("app.data_import.pobierz_temperatury_zakres", blad_zakresu)
        csv_fallback = (
            "wlasciciel;lokal;data;medium;zuzycie;koszt\n"
            "jan;Mieszkanie Wilda;2026-02-03;prad;8;11\n"
        ).encode("utf-8")
        raport2 = importuj_odczyty_csv(io.BytesIO(csv_fallback), pobierz_pogode=True)
        assert raport2.przyjete == 1
        assert len(raport2.ostrzezenia) == 1
        o4 = db.session.scalar(select(Odczyt).where(Odczyt.data == date(2026, 2, 3)))
        assert o4.temperatura_srednia is None and o4.zrodlo_pogody == ZRODLO_BRAK


def test_import_bez_poprawnych_wierszy_nie_wywoluje_pogody(app, dane_bazowe, monkeypatch):
    def nie_wywoluj(*_args, **_kwargs):
        raise AssertionError("Klient pogody nie powinien zostać wywołany.")

    monkeypatch.setattr("app.data_import.pobierz_temperatury_zakres", nie_wywoluj)
    zly_csv = (
        "wlasciciel;lokal;data;medium;zuzycie;koszt\n"
        "jan;Nieznany;2026-02-01;prad;1;1\n"
    ).encode("utf-8")
    with app.app_context():
        raport = importuj_odczyty_csv(io.BytesIO(zly_csv), pobierz_pogode=True)
        assert raport.przyjete == 0
        assert len(raport.odrzucone) == 1


def test_analiza_statystyki_izolacja_i_deduplikacja_temperatury(app, dane_bazowe):
    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        admin = db.session.get(Uzytkownik, dane_bazowe["admin_id"])
        dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], "2026-01-15", "prad", "100", "80", temperatura_srednia="0")
        dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], "2026-01-15", "woda", "10", "120", temperatura_srednia="0")
        dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], "2026-01-20", "gaz", "20", "100", temperatura_srednia="6")
        dodaj_odczyt(jan, dane_bazowe["garaz_id"], "2026-01-15", "prad", "40", "50", pobierz_pogode=False)
        dodaj_odczyt(admin, dane_bazowe["biuro_id"], "2026-01-15", "gaz", "50", "200", temperatura_srednia="0")

        rekordy_jan = pobierz_odczyty_rekordy(jan)
        rekordy_admin = pobierz_odczyty_rekordy(admin)

    assert len(rekordy_jan) == 4
    assert len(rekordy_admin) == 5

    df = zbuduj_dataframe(rekordy_jan)
    miesieczne = statystyki_miesieczne(df)
    assert miesieczne == [
        {
            "miesiac": "2026-01",
            "liczba": 4,
            "suma_kosztow": 350.0,
            "srednia_temp": 3.0,
        }
    ]
    assert [m["medium"] for m in koszty_wedlug_mediow(df)] == ["prad", "woda", "gaz"]
    lokale = porownanie_lokali(df)
    assert [(l["lokal"], l["koszt_na_m2"]) for l in lokale] == [
        ("Mieszkanie Wilda", 6.0),
        ("Garaz", 2.5),
    ]


def test_analiza_korelacja_wykresy_i_pusty_dataframe(app, dane_bazowe):
    df_pusty = zbuduj_dataframe([])
    assert statystyki_miesieczne(df_pusty) == []
    assert koszty_wedlug_mediow(df_pusty) == []
    assert porownanie_lokali(df_pusty) == []
    assert oblicz_korelacje(df_pusty, "prad")["r"] is None
    assert wykres_koszty_miesieczne(df_pusty) is None
    assert wykres_udzial_mediow(df_pusty, ETYKIETY) is None
    assert wykres_zuzycie_vs_temperatura(df_pusty, "prad", "Prąd") is None

    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        for dzien, zuzycie, temp in (("01", "10", "0"), ("02", "20", "5"), ("03", "30", "10")):
            dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], f"2026-01-{dzien}", "prad", zuzycie, "50", temperatura_srednia=temp)
        for dzien, zuzycie, temp in (("01", "30", "0"), ("02", "20", "5"), ("03", "10", "10")):
            dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], f"2026-01-{dzien}", "ogrzewanie", zuzycie, "50", temperatura_srednia=temp)
        for dzien, temp in (("01", "0"), ("02", "5"), ("03", "10")):
            dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], f"2026-01-{dzien}", "gaz", "10", "50", temperatura_srednia=temp)
        for dzien, zuzycie, temp in (("01", "5", "0"), ("02", "10", "5")):
            dodaj_odczyt(jan, dane_bazowe["mieszkanie_id"], f"2026-01-{dzien}", "woda", zuzycie, "20", temperatura_srednia=temp)
        rekordy = pobierz_odczyty_rekordy(jan)

    df = zbuduj_dataframe(rekordy)
    assert oblicz_korelacje(df, "prad")["r"] == 1.0
    assert oblicz_korelacje(df, "ogrzewanie")["r"] == -1.0
    assert oblicz_korelacje(df, "gaz")["r"] is None
    assert oblicz_korelacje(df, "woda")["r"] is None

    for png in (
        wykres_koszty_miesieczne(df),
        wykres_udzial_mediow(df, ETYKIETY),
        wykres_zuzycie_vs_temperatura(df, "ogrzewanie", "Ogrzewanie"),
    ):
        assert png is not None and png.startswith(PNG_MAGIC) and len(png) > 1000


def test_eksport_csv_i_ochrona_przed_formulami():
    pusty = eksportuj_odczyty_csv([])
    assert pusty.startswith(b"\xef\xbb\xbf")
    assert tuple(pusty.decode("utf-8-sig").splitlines()[0].split(";")) == KOLUMNY_EKSPORTU_CSV

    rekordy = [
        SimpleNamespace(
            wlasciciel="jan",
            lokal="=CMD|test",
            data=date(2026, 1, 15),
            medium="prad",
            zuzycie=Decimal("10.500"),
            koszt=Decimal("12.34"),
            temperatura_srednia=Decimal("-5.20"),
        ),
        SimpleNamespace(
            wlasciciel="  +SUM(A1)",
            lokal="Mieszkanie",
            data=date(2026, 1, 16),
            medium="gaz",
            zuzycie=Decimal("2.000"),
            koszt=Decimal("4.00"),
            temperatura_srednia=None,
        ),
    ]
    linie = eksportuj_odczyty_csv(rekordy).decode("utf-8-sig").splitlines()
    assert len(linie) == 3
    assert linie[1] == "jan;'=CMD|test;2026-01-15;prad;10,500;12,34;-5,20"
    assert linie[2] == "'  +SUM(A1);Mieszkanie;2026-01-16;gaz;2,000;4,00;"