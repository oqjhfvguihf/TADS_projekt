from decimal import Decimal

from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField, FileRequired
from wtforms import BooleanField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, InputRequired, Length, Optional, ValidationError

from app.models import DOSTEPNE_MEDIA, TYPY_OGRZEWANIA
from app.services import (
    BladWalidacji,
    MAKS_KOSZT,
    MAKS_POWIERZCHNIA,
    MAKS_ZUZYCIE,
    waliduj_date,
    waliduj_decimal,
    waliduj_tekst,
    waliduj_temperature,
    waliduj_wspolrzedne,
)

ETYKIETY_OGRZEWANIA = {
    "miejskie": "Miejskie",
    "gaz": "Gazowe",
    "prad": "Elektryczne",
    "pompa": "Pompa ciepła",
}

ETYKIETY_MEDIOW = {
    "prad": "Prąd (kWh)",
    "woda": "Woda (m³)",
    "gaz": "Gaz (m³)",
    "ogrzewanie": "Ogrzewanie (GJ)",
}

OPCJE_OGRZEWANIA = [(klucz, ETYKIETY_OGRZEWANIA[klucz]) for klucz in TYPY_OGRZEWANIA]
OPCJE_MEDIOW = [(klucz, ETYKIETY_MEDIOW[klucz]) for klucz in DOSTEPNE_MEDIA]


def _przytnij(wartosc):
    if isinstance(wartosc, str):
        return wartosc.strip()
    return wartosc


class FormularzLogowania(FlaskForm):
    login = StringField(
        "Login",
        filters=[_przytnij],
        validators=[
            DataRequired(message="Podaj login."),
            Length(max=60, message="Login może mieć maksymalnie 60 znaków."),
        ],
    )
    haslo = PasswordField(
        "Hasło",
        validators=[
            DataRequired(message="Podaj hasło."),
            Length(max=256, message="Hasło jest za długie."),
        ],
    )
    submit = SubmitField("Zaloguj się")


class FormularzLokalu(FlaskForm):
    nazwa = StringField(
        "Nazwa lokalu",
        filters=[_przytnij],
        validators=[
            DataRequired(message="Podaj nazwę lokalu."),
            Length(max=80, message="Nazwa może mieć maksymalnie 80 znaków."),
        ],
    )
    miasto = StringField(
        "Miasto",
        filters=[_przytnij],
        validators=[
            DataRequired(message="Podaj miasto."),
            Length(max=80, message="Miasto może mieć maksymalnie 80 znaków."),
        ],
    )
    powierzchnia_m2 = StringField(
        "Powierzchnia (m²)",
        filters=[_przytnij],
        render_kw={"inputmode": "decimal", "placeholder": "np. 48,50"},
        validators=[
            DataRequired(message="Podaj powierzchnię lokalu."),
            Length(max=32, message="Wartość powierzchni jest za długa."),
        ],
    )
    typ_ogrzewania = SelectField(
        "Typ ogrzewania",
        choices=OPCJE_OGRZEWANIA,
        validators=[InputRequired(message="Wybierz typ ogrzewania.")],
    )
    szerokosc_geo = StringField(
        "Szerokość geograficzna (opcjonalnie)",
        filters=[_przytnij],
        render_kw={"inputmode": "decimal", "placeholder": "np. 52.4064"},
        validators=[
            Optional(),
            Length(max=32, message="Wartość szerokości geograficznej jest za długa."),
        ],
    )
    dlugosc_geo = StringField(
        "Długość geograficzna (opcjonalnie)",
        filters=[_przytnij],
        render_kw={"inputmode": "decimal", "placeholder": "np. 16.9252"},
        validators=[
            Optional(),
            Length(max=32, message="Wartość długości geograficznej jest za długa."),
        ],
    )
    submit = SubmitField("Zapisz lokal")

    def validate_nazwa(self, pole):
        if pole.errors:
            return
        try:
            waliduj_tekst(pole.data, "Nazwa", 80)
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc

    def validate_miasto(self, pole):
        if pole.errors:
            return
        try:
            waliduj_tekst(pole.data, "Miasto", 80)
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc

    def validate_powierzchnia_m2(self, pole):
        if pole.errors:
            return
        try:
            waliduj_decimal(
                pole.data,
                "Powierzchnia (m²)",
                miejsca=2,
                scisle_wieksze_od=Decimal("0"),
                maksimum=MAKS_POWIERZCHNIA,
            )
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc

    def validate(self, extra_validators=None):
        ok = super().validate(extra_validators=extra_validators)
        szer_raw = self.szerokosc_geo.data
        dlug_raw = self.dlugosc_geo.data

        if szer_raw and not self.szerokosc_geo.errors:
            try:
                waliduj_wspolrzedne(szer_raw, "0")
            except BladWalidacji as exc:
                self.szerokosc_geo.errors.append(str(exc))
                ok = False

        if dlug_raw and not self.dlugosc_geo.errors:
            try:
                waliduj_wspolrzedne("0", dlug_raw)
            except BladWalidacji as exc:
                self.dlugosc_geo.errors.append(str(exc))
                ok = False

        if not self.szerokosc_geo.errors and not self.dlugosc_geo.errors:
            try:
                waliduj_wspolrzedne(szer_raw, dlug_raw)
            except BladWalidacji as exc:
                cel = self.dlugosc_geo if szer_raw else self.szerokosc_geo
                cel.errors.append(str(exc))
                ok = False

        return ok


class FormularzOdczytu(FlaskForm):
    lokal_id = SelectField(
        "Lokal",
        coerce=int,
        choices=[],
        validators=[InputRequired(message="Wybierz lokal.")],
    )
    data_odczytu = StringField(
        "Data odczytu",
        filters=[_przytnij],
        render_kw={"type": "date"},
        validators=[
            DataRequired(message="Podaj datę odczytu."),
            Length(max=10, message="Użyj formatu RRRR-MM-DD."),
        ],
    )
    medium = SelectField(
        "Medium",
        choices=OPCJE_MEDIOW,
        validators=[InputRequired(message="Wybierz medium.")],
    )
    zuzycie = StringField(
        "Zużycie",
        filters=[_przytnij],
        render_kw={"inputmode": "decimal", "placeholder": "np. 120,500"},
        validators=[
            DataRequired(message="Podaj wartość zużycia."),
            Length(max=32, message="Wartość zużycia jest za długa."),
        ],
    )
    koszt = StringField(
        "Koszt (zł)",
        filters=[_przytnij],
        render_kw={"inputmode": "decimal", "placeholder": "np. 135,20"},
        validators=[
            DataRequired(message="Podaj koszt."),
            Length(max=32, message="Wartość kosztu jest za długa."),
        ],
    )
    temperatura_srednia = StringField(
        "Średnia temperatura (°C, opcjonalnie)",
        filters=[_przytnij],
        render_kw={"inputmode": "decimal", "placeholder": "puste = pobierz z Open-Meteo"},
        validators=[
            Optional(),
            Length(max=16, message="Wartość temperatury jest za długa."),
        ],
    )
    submit = SubmitField("Zapisz odczyt")

    def validate_data_odczytu(self, pole):
        if pole.errors:
            return
        try:
            waliduj_date(pole.data, "Data odczytu")
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc

    def validate_zuzycie(self, pole):
        if pole.errors:
            return
        try:
            waliduj_decimal(
                pole.data,
                "Zużycie",
                miejsca=3,
                minimum=Decimal("0"),
                maksimum=MAKS_ZUZYCIE,
            )
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc

    def validate_koszt(self, pole):
        if pole.errors:
            return
        try:
            waliduj_decimal(
                pole.data,
                "Koszt",
                miejsca=2,
                minimum=Decimal("0"),
                maksimum=MAKS_KOSZT,
            )
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc

    def validate_temperatura_srednia(self, pole):
        if pole.errors:
            return
        try:
            waliduj_temperature(pole.data)
        except BladWalidacji as exc:
            raise ValidationError(str(exc)) from exc


class FormularzImportuCSV(FlaskForm):
    plik = FileField(
        "Plik CSV",
        validators=[
            FileRequired(message="Wybierz plik CSV."),
            FileAllowed(["csv"], message="Dozwolone są wyłącznie pliki .csv."),
        ],
    )
    pobierz_pogode = BooleanField(
        "Pobierz brakujące temperatury z Open-Meteo",
        default=True,
    )
    submit = SubmitField("Importuj odczyty")


class FormularzUsuniecia(FlaskForm):
    pass