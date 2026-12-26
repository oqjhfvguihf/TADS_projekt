import csv
import math
import random
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

KATALOG_DANE = Path(__file__).resolve().parent.parent / "dane"


def na_pl(wartosc, miejsca):
    kwant = Decimal(1).scaleb(-miejsca)
    zaokraglona = Decimal(str(wartosc)).quantize(kwant, rounding=ROUND_HALF_UP)
    return str(zaokraglona).replace(".", ",")


def czynnik_sezonowy(miesiac):
    return 0.55 + 0.45 * math.cos(2 * math.pi * (miesiac - 1) / 12)


def generuj():
    rng = random.Random(42)
    KATALOG_DANE.mkdir(parents=True, exist_ok=True)
    sciezka = KATALOG_DANE / "odczyty_przykladowe.csv"

    wiersze = []
    for miesiac in range(1, 13):
        dzien = date(2026, miesiac, 1).isoformat()
        sezon = czynnik_sezonowy(miesiac)

        prad_wilda = 155 + 25 * sezon + rng.uniform(-12, 12)
        woda_wilda = 7.2 + rng.uniform(-0.8, 0.9)
        ogrz_wilda = 0.4 + 4.8 * sezon + rng.uniform(-0.3, 0.4)

        wiersze.append(["jan", "Mieszkanie Wilda", dzien, "prad", na_pl(prad_wilda, 3), na_pl(prad_wilda * 1.12, 2), ""])
        wiersze.append(["jan", "Mieszkanie Wilda", dzien, "woda", na_pl(woda_wilda, 3), na_pl(woda_wilda * 14.5, 2), ""])
        wiersze.append(["jan", "Mieszkanie Wilda", dzien, "ogrzewanie", na_pl(ogrz_wilda, 3), na_pl(ogrz_wilda * 118.0, 2), ""])

        prad_biuro = 380 + 40 * sezon + rng.uniform(-25, 25)
        woda_biuro = 11.5 + rng.uniform(-1.5, 1.5)
        gaz_biuro = 25 + 210 * sezon + rng.uniform(-15, 15)

        wiersze.append(["admin", "Biuro Kazimierz", dzien, "prad", na_pl(prad_biuro, 3), na_pl(prad_biuro * 1.18, 2), ""])
        wiersze.append(["admin", "Biuro Kazimierz", dzien, "woda", na_pl(woda_biuro, 3), na_pl(woda_biuro * 15.2, 2), ""])
        wiersze.append(["admin", "Biuro Kazimierz", dzien, "gaz", na_pl(gaz_biuro, 3), na_pl(gaz_biuro * 3.45, 2), ""])

    with sciezka.open("w", encoding="utf-8-sig", newline="") as plik:
        writer = csv.writer(plik, delimiter=";")
        writer.writerow(["wlasciciel", "lokal", "data", "medium", "zuzycie", "koszt", "temperatura_srednia"])
        writer.writerows(wiersze)

    print(f"Wygenerowano {len(wiersze)} wierszy w {sciezka}")


if __name__ == "__main__":
    generuj()