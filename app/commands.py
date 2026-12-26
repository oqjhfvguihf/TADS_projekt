from decimal import Decimal

import click
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.data_import import BladImportu, importuj_odczyty_csv
from app.extensions import db
from app.models import DOSTEPNE_ROLE, Uzytkownik
from app.services import BladKonfliktu, dodaj_lokal

MIN_DLUGOSC_HASLA = 12

DEMO_LOKALE = (
    ("jan", "Mieszkanie Wilda", "Poznań", Decimal("48.50"), "miejskie", 52.4064, 16.9252),
    ("admin", "Biuro Kazimierz", "Kraków", Decimal("92.00"), "gaz", 50.0647, 19.9450),
)


def zarejestruj_komendy(app):
    @app.cli.command("create-user")
    @click.argument("login")
    @click.option(
        "--rola",
        type=click.Choice(DOSTEPNE_ROLE),
        default="lokator",
        show_default=True,
    )
    @click.password_option(prompt="Hasło", confirmation_prompt="Powtórz hasło")
    def utworz_uzytkownika(login, rola, password):
        login = login.strip()
        if not login:
            raise click.ClickException("Login nie może być pusty.")
        if len(password) < MIN_DLUGOSC_HASLA:
            raise click.ClickException(
                f"Hasło musi mieć co najmniej {MIN_DLUGOSC_HASLA} znaków."
            )

        istniejacy = db.session.scalar(
            select(Uzytkownik).where(Uzytkownik.login == login)
        )
        if istniejacy is not None:
            raise click.ClickException(f"Użytkownik '{login}' już istnieje.")

        uzytkownik = Uzytkownik(login=login, rola=rola)
        uzytkownik.ustaw_haslo(password)
        db.session.add(uzytkownik)
        try:
            db.session.commit()
        except IntegrityError as exc:
            db.session.rollback()
            raise click.ClickException("Nie udało się zapisać użytkownika.") from exc

        click.echo(f"Utworzono konto '{login}' z rolą '{rola}'.")

    @app.cli.command("seed-demo-lokale")
    def zasil_demo_lokale():
        utworzone = 0
        pominiete = 0
        for login, nazwa, miasto, metraz, ogrzewanie, szer, dlug in DEMO_LOKALE:
            uzytkownik = db.session.scalar(
                select(Uzytkownik).where(Uzytkownik.login == login)
            )
            if uzytkownik is None:
                raise click.ClickException(
                    f"Brak użytkownika '{login}'. Najpierw uruchom create-user."
                )
            try:
                dodaj_lokal(
                    uzytkownik=uzytkownik,
                    nazwa=nazwa,
                    miasto=miasto,
                    powierzchnia_m2=metraz,
                    typ_ogrzewania=ogrzewanie,
                    szerokosc_geo=szer,
                    dlugosc_geo=dlug,
                    pobierz_wspolrzedne_auto=False,
                )
                utworzone += 1
            except BladKonfliktu:
                pominiete += 1
        click.echo(f"Demo lokale: utworzono {utworzone}, pominięto istniejące {pominiete}.")

    @app.cli.command("import-odczyty")
    @click.argument("sciezka", type=click.Path(exists=True, dir_okay=False, readable=True))
    @click.option("--bez-pogody", is_flag=True, help="Nie pobieraj temperatury z Open-Meteo.")
    def importuj_odczyty(sciezka, bez_pogody):
        try:
            raport = importuj_odczyty_csv(sciezka, pobierz_pogode=not bez_pogody)
        except BladImportu as exc:
            raise click.ClickException(str(exc)) from exc

        click.echo(f"Przyjęto: {raport.przyjete}")
        click.echo(f"Odrzucono: {len(raport.odrzucone)}")
        for pozycja in raport.odrzucone:
            click.echo(f"  wiersz {pozycja['wiersz']}: {pozycja['powod']}")
        for ostrzezenie in raport.ostrzezenia:
            click.echo(f"  ostrzeżenie: {ostrzezenie}")