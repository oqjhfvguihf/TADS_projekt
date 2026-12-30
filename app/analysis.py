import csv
import io
import math
from datetime import date

import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from sqlalchemy import select

from app.extensions import db
from app.models import DOSTEPNE_MEDIA, Lokal, Odczyt, Uzytkownik
from app.services import MIN_ROK, czy_zarzadca, waliduj_int, waliduj_wybor

KOLUMNY_DF = (
    "wlasciciel",
    "lokal_id",
    "lokal",
    "miasto",
    "powierzchnia_m2",
    "typ_ogrzewania",
    "data",
    "miesiac",
    "medium",
    "zuzycie",
    "koszt",
    "temperatura_srednia",
    "zrodlo_pogody",
)

KOLUMNY_EKSPORTU_CSV = (
    "wlasciciel",
    "lokal",
    "data",
    "medium",
    "zuzycie",
    "koszt",
    "temperatura_srednia",
)

NIEBEZPIECZNE_PREFIKSY_CSV = ("=", "+", "-", "@", "\t", "\r")


def pobierz_odczyty_rekordy(uzytkownik, lokal_id=None, medium=None, rok=None):
    zapytanie = (
        select(
            Uzytkownik.login.label("wlasciciel"),
            Lokal.id.label("lokal_id"),
            Lokal.nazwa.label("lokal"),
            Lokal.miasto.label("miasto"),
            Lokal.powierzchnia_m2.label("powierzchnia_m2"),
            Lokal.typ_ogrzewania.label("typ_ogrzewania"),
            Odczyt.data.label("data"),
            Odczyt.medium.label("medium"),
            Odczyt.zuzycie.label("zuzycie"),
            Odczyt.koszt.label("koszt"),
            Odczyt.temperatura_srednia.label("temperatura_srednia"),
            Odczyt.zrodlo_pogody.label("zrodlo_pogody"),
        )
        .select_from(Odczyt)
        .join(Lokal, Odczyt.lokal_id == Lokal.id)
        .join(Uzytkownik, Lokal.wlasciciel_id == Uzytkownik.id)
    )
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
    zapytanie = zapytanie.order_by(Odczyt.data.asc(), Odczyt.id.asc())
    return db.session.execute(zapytanie).all()


def zbuduj_dataframe(rekordy):
    if not rekordy:
        df = pd.DataFrame(columns=list(KOLUMNY_DF))
        for kolumna in ("powierzchnia_m2", "zuzycie", "koszt", "temperatura_srednia"):
            df[kolumna] = df[kolumna].astype(float)
        return df

    wiersze = [
        {
            "wlasciciel": r.wlasciciel,
            "lokal_id": int(r.lokal_id),
            "lokal": r.lokal,
            "miasto": r.miasto,
            "powierzchnia_m2": float(r.powierzchnia_m2),
            "typ_ogrzewania": r.typ_ogrzewania,
            "data": r.data,
            "miesiac": r.data.strftime("%Y-%m"),
            "medium": r.medium,
            "zuzycie": float(r.zuzycie),
            "koszt": float(r.koszt),
            "temperatura_srednia": (
                float(r.temperatura_srednia)
                if r.temperatura_srednia is not None
                else float("nan")
            ),
            "zrodlo_pogody": r.zrodlo_pogody,
        }
        for r in rekordy
    ]
    return pd.DataFrame(wiersze, columns=list(KOLUMNY_DF))


def statystyki_miesieczne(df):
    if df.empty:
        return []

    koszty = (
        df.groupby("miesiac", as_index=False)
        .agg(
            liczba=("koszt", "count"),
            suma_kosztow=("koszt", "sum"),
        )
        .sort_values("miesiac")
    )
    temperatury = (
        df.dropna(subset=["temperatura_srednia"])
        .drop_duplicates(subset=["lokal_id", "data"])
        .groupby("miesiac", as_index=False)["temperatura_srednia"]
        .mean()
        .rename(columns={"temperatura_srednia": "srednia_temp"})
    )
    polaczone = koszty.merge(temperatury, on="miesiac", how="left")

    return [
        {
            "miesiac": str(w["miesiac"]),
            "liczba": int(w["liczba"]),
            "suma_kosztow": round(float(w["suma_kosztow"]), 2),
            "srednia_temp": (
                round(float(w["srednia_temp"]), 2)
                if pd.notna(w["srednia_temp"])
                else None
            ),
        }
        for w in polaczone.to_dict(orient="records")
    ]


def koszty_wedlug_mediow(df):
    if df.empty:
        return []

    grupa = (
        df.groupby("medium", as_index=False)
        .agg(
            liczba=("koszt", "count"),
            suma_zuzycia=("zuzycie", "sum"),
            suma_kosztow=("koszt", "sum"),
        )
        .sort_values("suma_kosztow", ascending=False)
    )
    return [
        {
            "medium": str(w["medium"]),
            "liczba": int(w["liczba"]),
            "suma_zuzycia": round(float(w["suma_zuzycia"]), 3),
            "suma_kosztow": round(float(w["suma_kosztow"]), 2),
        }
        for w in grupa.to_dict(orient="records")
    ]


def porownanie_lokali(df):
    if df.empty:
        return []

    grupa = df.groupby(
        ["lokal_id", "lokal", "miasto", "powierzchnia_m2"],
        as_index=False,
    ).agg(
        liczba=("koszt", "count"),
        suma_kosztow=("koszt", "sum"),
    )
    grupa["koszt_na_m2"] = grupa["suma_kosztow"] / grupa["powierzchnia_m2"]
    grupa = grupa.sort_values(["koszt_na_m2", "lokal"], ascending=[False, True])

    return [
        {
            "lokal_id": int(w["lokal_id"]),
            "lokal": str(w["lokal"]),
            "miasto": str(w["miasto"]),
            "powierzchnia_m2": round(float(w["powierzchnia_m2"]), 2),
            "liczba": int(w["liczba"]),
            "suma_kosztow": round(float(w["suma_kosztow"]), 2),
            "koszt_na_m2": round(float(w["koszt_na_m2"]), 2),
        }
        for w in grupa.to_dict(orient="records")
    ]


def _opisz_korelacje(r):
    sila = abs(r)
    if sila < 0.2:
        return "brak wyraźnej zależności liniowej"
    kierunek = "dodatnia" if r > 0 else "ujemna"
    if sila < 0.5:
        return f"słaba zależność {kierunek}"
    if sila < 0.7:
        return f"umiarkowana zależność {kierunek}"
    return f"silna zależność {kierunek}"


def oblicz_korelacje(df, medium):
    podzbior = df[df["medium"] == medium].dropna(subset=["temperatura_srednia"])
    liczba = len(podzbior)
    if liczba < 3:
        return {
            "liczba": liczba,
            "r": None,
            "opis": "Za mało danych z temperaturą (minimum 3 odczyty).",
        }
    if podzbior["zuzycie"].nunique() < 2 or podzbior["temperatura_srednia"].nunique() < 2:
        return {
            "liczba": liczba,
            "r": None,
            "opis": "Brak zmienności danych do obliczenia korelacji.",
        }
    r = float(podzbior["zuzycie"].corr(podzbior["temperatura_srednia"]))
    if not math.isfinite(r):
        return {
            "liczba": liczba,
            "r": None,
            "opis": "Nie udało się obliczyć korelacji.",
        }
    r_zaokr = round(r, 3)
    return {
        "liczba": liczba,
        "r": r_zaokr,
        "opis": _opisz_korelacje(r_zaokr),
    }


def _zapisz_png(fig):
    FigureCanvasAgg(fig)
    bufor = io.BytesIO()
    fig.savefig(bufor, format="png", bbox_inches="tight")
    return bufor.getvalue()


def _ustaw_styl_osi(ax, siatka_os):
    ax.grid(axis=siatka_os, linestyle="--", alpha=0.5, color="#cbd2d9")
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(colors="#52606d")


def wykres_koszty_miesieczne(df, tytul="Koszty miesięczne (zł)"):
    dane = statystyki_miesieczne(df)
    if not dane:
        return None

    os_x = [d["miesiac"] for d in dane]
    wartosci = [d["suma_kosztow"] for d in dane]

    fig = Figure(figsize=(8.0, 4.0), dpi=110)
    ax = fig.add_subplot(111)
    ax.bar(os_x, wartosci, color="#0b69a3", width=0.65)
    ax.set_title(tytul, fontsize=12, fontweight="bold", color="#1f2933", pad=12)
    ax.set_ylabel("Koszt (zł)", color="#52606d")
    ax.set_ylim(bottom=0)
    if len(os_x) > 6:
        ax.tick_params(axis="x", rotation=35)
    _ustaw_styl_osi(ax, "y")
    fig.tight_layout()
    return _zapisz_png(fig)


def wykres_udzial_mediow(df, etykiety_mediow, tytul="Koszty według mediów (zł)"):
    dane = koszty_wedlug_mediow(df)
    if not dane:
        return None

    odwrocone = list(reversed(dane))
    etykiety = [etykiety_mediow.get(d["medium"], d["medium"]) for d in odwrocone]
    wartosci = [d["suma_kosztow"] for d in odwrocone]

    fig = Figure(figsize=(7.5, 3.6), dpi=110)
    ax = fig.add_subplot(111)
    ax.barh(etykiety, wartosci, color="#0b69a3", height=0.55)
    ax.set_title(tytul, fontsize=12, fontweight="bold", color="#1f2933", pad=12)
    ax.set_xlabel("Koszt (zł)", color="#52606d")
    ax.set_xlim(left=0)
    _ustaw_styl_osi(ax, "x")
    fig.tight_layout()
    return _zapisz_png(fig)


def wykres_zuzycie_vs_temperatura(df, medium, etykieta_medium):
    podzbior = df[df["medium"] == medium].dropna(subset=["temperatura_srednia"])
    if podzbior.empty:
        return None

    x = podzbior["temperatura_srednia"]
    y = podzbior["zuzycie"]

    fig = Figure(figsize=(7.5, 4.0), dpi=110)
    ax = fig.add_subplot(111)
    ax.scatter(x, y, color="#0b69a3", alpha=0.85, s=48)

    if len(podzbior) >= 3 and x.nunique() >= 2:
        xm = x.mean()
        ym = y.mean()
        mianownik = ((x - xm) ** 2).sum()
        if mianownik > 0:
            a = ((x - xm) * (y - ym)).sum() / mianownik
            b = ym - a * xm
            x_min = float(x.min())
            x_max = float(x.max())
            ax.plot(
                [x_min, x_max],
                [a * x_min + b, a * x_max + b],
                color="#b91c1c",
                linestyle="--",
                linewidth=1.5,
                label="Linia trendu",
            )
            ax.legend(frameon=False)

    ax.set_title(
        f"Zużycie a temperatura — {etykieta_medium}",
        fontsize=12,
        fontweight="bold",
        color="#1f2933",
        pad=12,
    )
    ax.set_xlabel("Średnia temperatura (°C)", color="#52606d")
    ax.set_ylabel("Zużycie", color="#52606d")
    _ustaw_styl_osi(ax, "both")
    fig.tight_layout()
    return _zapisz_png(fig)


def _bezpieczna_komorka_csv(wartosc):
    tekst = "" if wartosc is None else str(wartosc)
    if tekst and (
        tekst[0] in NIEBEZPIECZNE_PREFIKSY_CSV
        or tekst.lstrip()[:1] in ("=", "+", "-", "@")
    ):
        return "'" + tekst
    return tekst


def eksportuj_odczyty_csv(rekordy):
    bufor = io.StringIO(newline="")
    writer = csv.writer(bufor, delimiter=";", lineterminator="\r\n")
    writer.writerow(KOLUMNY_EKSPORTU_CSV)
    for r in rekordy:
        writer.writerow(
            [
                _bezpieczna_komorka_csv(r.wlasciciel),
                _bezpieczna_komorka_csv(r.lokal),
                r.data.isoformat(),
                r.medium,
                f"{r.zuzycie:.3f}".replace(".", ","),
                f"{r.koszt:.2f}".replace(".", ","),
                (
                    f"{r.temperatura_srednia:.2f}".replace(".", ",")
                    if r.temperatura_srednia is not None
                    else ""
                ),
            ]
        )
    return bufor.getvalue().encode("utf-8-sig")