import click
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import DOSTEPNE_ROLE, Uzytkownik

MIN_DLUGOSC_HASLA = 12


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