"""Ograniczenia CHECK dla rol, mediow, ogrzewania i wspolrzednych

Revision ID: 95d6b0604c5e
Revises: 866b529eb9aa
Create Date: 2026-12-23 16:13:59.576089

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '95d6b0604c5e'
down_revision = '866b529eb9aa'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("uzytkownik") as batch_op:
        batch_op.create_check_constraint(
            "ck_uzytkownik_rola",
            "rola IN ('lokator', 'zarzadca')",
        )

    with op.batch_alter_table("lokal") as batch_op:
        batch_op.create_check_constraint(
            "ck_lokal_typ_ogrzewania",
            "typ_ogrzewania IN ('miejskie', 'gaz', 'prad', 'pompa')",
        )
        batch_op.create_check_constraint(
            "ck_lokal_szerokosc_zakres",
            "szerokosc_geo IS NULL OR (szerokosc_geo >= -90 AND szerokosc_geo <= 90)",
        )
        batch_op.create_check_constraint(
            "ck_lokal_dlugosc_zakres",
            "dlugosc_geo IS NULL OR (dlugosc_geo >= -180 AND dlugosc_geo <= 180)",
        )
        batch_op.create_check_constraint(
            "ck_lokal_wspolrzedne_para",
            "(szerokosc_geo IS NULL AND dlugosc_geo IS NULL) OR "
            "(szerokosc_geo IS NOT NULL AND dlugosc_geo IS NOT NULL)",
        )

    with op.batch_alter_table("odczyt") as batch_op:
        batch_op.create_check_constraint(
            "ck_odczyt_medium",
            "medium IN ('prad', 'woda', 'gaz', 'ogrzewanie')",
        )
        batch_op.create_check_constraint(
            "ck_odczyt_temperatura_zakres",
            "temperatura_srednia IS NULL OR "
            "(temperatura_srednia >= -90 AND temperatura_srednia <= 60)",
        )


def downgrade():
    with op.batch_alter_table("odczyt") as batch_op:
        batch_op.drop_constraint("ck_odczyt_temperatura_zakres", type_="check")
        batch_op.drop_constraint("ck_odczyt_medium", type_="check")

    with op.batch_alter_table("lokal") as batch_op:
        batch_op.drop_constraint("ck_lokal_wspolrzedne_para", type_="check")
        batch_op.drop_constraint("ck_lokal_dlugosc_zakres", type_="check")
        batch_op.drop_constraint("ck_lokal_szerokosc_zakres", type_="check")
        batch_op.drop_constraint("ck_lokal_typ_ogrzewania", type_="check")

    with op.batch_alter_table("uzytkownik") as batch_op:
        batch_op.drop_constraint("ck_uzytkownik_rola", type_="check")