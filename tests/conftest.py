from decimal import Decimal

import pytest

from app import create_app
from app.extensions import db
from app.models import Lokal, Uzytkownik


@pytest.fixture()
def app():
    aplikacja = create_app("testing")
    with aplikacja.app_context():
        db.create_all()
    yield aplikacja
    with aplikacja.app_context():
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture()
def klient(app):
    return app.test_client()


@pytest.fixture()
def dane_bazowe(app):
    with app.app_context():
        jan = Uzytkownik(login="jan", rola="lokator", aktywne=True)
        jan.ustaw_haslo("haslo_jan")
        admin = Uzytkownik(login="admin", rola="zarzadca", aktywne=True)
        admin.ustaw_haslo("haslo_admin")
        wylaczony = Uzytkownik(login="off", rola="lokator", aktywne=False)
        wylaczony.ustaw_haslo("haslo_off")
        db.session.add_all([jan, admin, wylaczony])
        db.session.flush()

        mieszkanie = Lokal(
            nazwa="Mieszkanie Wilda",
            miasto="Poznan",
            szerokosc_geo=52.40,
            dlugosc_geo=16.92,
            powierzchnia_m2=Decimal("50.00"),
            typ_ogrzewania="miejskie",
            wlasciciel_id=jan.id,
        )
        garaz = Lokal(
            nazwa="Garaz",
            miasto="Poznan",
            szerokosc_geo=None,
            dlugosc_geo=None,
            powierzchnia_m2=Decimal("20.00"),
            typ_ogrzewania="prad",
            wlasciciel_id=jan.id,
        )
        biuro = Lokal(
            nazwa="Biuro Kazimierz",
            miasto="Krakow",
            szerokosc_geo=50.06,
            dlugosc_geo=19.94,
            powierzchnia_m2=Decimal("100.00"),
            typ_ogrzewania="gaz",
            wlasciciel_id=admin.id,
        )
        db.session.add_all([mieszkanie, garaz, biuro])
        db.session.commit()

        return {
            "jan_id": jan.id,
            "admin_id": admin.id,
            "off_id": wylaczony.id,
            "mieszkanie_id": mieszkanie.id,
            "garaz_id": garaz.id,
            "biuro_id": biuro.id,
        }