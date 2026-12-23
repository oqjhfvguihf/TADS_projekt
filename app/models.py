from datetime import date, datetime
from decimal import Decimal

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Numeric, String, UniqueConstraint, func, true
from sqlalchemy.orm import Mapped, mapped_column, relationship
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db

DOSTEPNE_ROLE = ("lokator", "zarzadca")
DOSTEPNE_MEDIA = ("prad", "woda", "gaz", "ogrzewanie")
TYPY_OGRZEWANIA = ("miejskie", "gaz", "prad", "pompa")

def warunek_dozwolone_wartosci(kolumna: str, wartosci: tuple[str, ...]) -> str:
    lista = ", ".join(f"'{wartosc}'" for wartosc in wartosci)
    return f"{kolumna} IN ({lista})"

class Uzytkownik(db.Model, UserMixin):
    __tablename__ = "uzytkownik"
    __table_args__ = (
        CheckConstraint(
            warunek_dozwolone_wartosci("rola", DOSTEPNE_ROLE),
            name="ck_uzytkownik_rola",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(60), unique=True, index=True, nullable=False)
    skrot_hasla: Mapped[str] = mapped_column(String(255), nullable=False)
    rola: Mapped[str] = mapped_column(String(20), default="lokator", server_default="lokator", nullable=False)
    aktywne: Mapped[bool] = mapped_column(default=True, server_default=true(), nullable=False)
    lokale: Mapped[list["Lokal"]] = relationship(back_populates="wlasciciel")

    def ustaw_haslo(self, haslo: str) -> None:
        self.skrot_hasla = generate_password_hash(haslo)

    def sprawdz_haslo(self, haslo: str) -> bool:
        return check_password_hash(self.skrot_hasla, haslo)

    @property
    def is_active(self) -> bool:
        return self.aktywne

    def ma_role(self, *role: str) -> bool:
        return self.rola in role


class Lokal(db.Model):
    __tablename__ = "lokal"
    __table_args__ = (
        UniqueConstraint("wlasciciel_id", "nazwa", name="uq_lokal_wlasciciel_nazwa"),
        CheckConstraint("powierzchnia_m2 > 0", name="ck_lokal_powierzchnia_dodatnia"),
        CheckConstraint(
            warunek_dozwolone_wartosci("typ_ogrzewania", TYPY_OGRZEWANIA),
            name="ck_lokal_typ_ogrzewania",
        ),
        CheckConstraint(
            "szerokosc_geo IS NULL OR (szerokosc_geo >= -90 AND szerokosc_geo <= 90)",
            name="ck_lokal_szerokosc_zakres",
        ),
        CheckConstraint(
            "dlugosc_geo IS NULL OR (dlugosc_geo >= -180 AND dlugosc_geo <= 180)",
            name="ck_lokal_dlugosc_zakres",
        ),
        CheckConstraint(
            "(szerokosc_geo IS NULL AND dlugosc_geo IS NULL) OR "
            "(szerokosc_geo IS NOT NULL AND dlugosc_geo IS NOT NULL)",
            name="ck_lokal_wspolrzedne_para",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    nazwa: Mapped[str] = mapped_column(String(80), nullable=False)
    miasto: Mapped[str] = mapped_column(String(80), nullable=False)
    szerokosc_geo: Mapped[float | None] = mapped_column(Float, nullable=True)
    dlugosc_geo: Mapped[float | None] = mapped_column(Float, nullable=True)
    powierzchnia_m2: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    typ_ogrzewania: Mapped[str] = mapped_column(String(30), nullable=False)
    utworzono: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    wlasciciel_id: Mapped[int] = mapped_column(
        ForeignKey("uzytkownik.id", name="fk_lokal_wlasciciel_id_uzytkownik"),
        index=True,
        nullable=False,
    )

    wlasciciel: Mapped["Uzytkownik"] = relationship(back_populates="lokale")
    odczyty: Mapped[list["Odczyt"]] = relationship(
        back_populates="lokal",
        cascade="all, delete-orphan",
    )


class Odczyt(db.Model):
    __tablename__ = "odczyt"
    __table_args__ = (
        UniqueConstraint("lokal_id", "data", "medium", name="uq_odczyt_lokal_data_medium"),
        CheckConstraint(
            warunek_dozwolone_wartosci("medium", DOSTEPNE_MEDIA),
            name="ck_odczyt_medium",
        ),
        CheckConstraint("zuzycie >= 0", name="ck_odczyt_zuzycie_nieujemne"),
        CheckConstraint("koszt >= 0", name="ck_odczyt_koszt_nieujemny"),
        CheckConstraint(
            "temperatura_srednia IS NULL OR "
            "(temperatura_srednia >= -90 AND temperatura_srednia <= 60)",
            name="ck_odczyt_temperatura_zakres",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    lokal_id: Mapped[int] = mapped_column(
        ForeignKey("lokal.id", name="fk_odczyt_lokal_id_lokal"),
        index=True,
        nullable=False,
    )
    data: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    medium: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    zuzycie: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    koszt: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    temperatura_srednia: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    zrodlo_pogody: Mapped[str | None] = mapped_column(String(30), nullable=True)
    utworzono: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    lokal: Mapped["Lokal"] = relationship(back_populates="odczyty")


