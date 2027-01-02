import time

from app.extensions import db, login_manager
from app.models import Uzytkownik
from app.services import dodaj_odczyt


def _naglowek_tokenu(klient, login, haslo):
    odpowiedz = klient.post("/api/v1/token", json={"login": login, "haslo": haslo})
    assert odpowiedz.status_code == 200
    dane = odpowiedz.get_json()
    assert dane["typ"] == "Bearer"
    return {"Authorization": f"Bearer {dane['token']}"}


def test_api_token_walidacja_i_uniewaznianie(app, klient, dane_bazowe):
    app.config["WTF_CSRF_ENABLED"] = True

    r_brak = klient.get("/api/v1/lokale")
    assert r_brak.status_code == 401
    assert r_brak.headers.get("WWW-Authenticate") == "Bearer"
    assert r_brak.is_json
    assert r_brak.get_json()["kod"] == 401

    assert klient.get("/api/v1/lokale", headers={"Authorization": "Bearer zle"}).status_code == 401
    assert klient.get("/api/v1/lokale", headers={"Authorization": "Basic abc"}).status_code == 401
    assert klient.post("/api/v1/token", data="nie-json", content_type="text/plain").status_code == 400
    assert klient.post("/api/v1/token", json=["jan", "haslo_jan"]).status_code == 400
    assert klient.post("/api/v1/token", json={"login": "", "haslo": "x"}).status_code == 400
    assert klient.post("/api/v1/token", json={"login": "jan", "haslo": "zle"}).status_code == 401
    assert klient.post("/api/v1/token", json={"login": "nieistnieje", "haslo": "zle"}).status_code == 401
    assert klient.post("/api/v1/token", json={"login": "off", "haslo": "haslo_off"}).status_code == 401

    r_tok = klient.post("/api/v1/token", json={"login": "jan", "haslo": "haslo_jan"})
    assert r_tok.status_code == 200
    assert "no-store" in r_tok.headers.get("Cache-Control", "")
    assert r_tok.get_json()["uzytkownik"]["login"] == "jan"
    hdr_jan = {"Authorization": f"Bearer {r_tok.get_json()['token']}"}
    hdr_admin = _naglowek_tokenu(klient, "admin", "haslo_admin")

    assert klient.get("/api/v1/lokale", headers=hdr_jan).status_code == 200

    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        jan.ustaw_haslo("nowe_haslo")
        db.session.commit()

    assert klient.get("/api/v1/lokale", headers=hdr_jan).status_code == 401

    with app.app_context():
        admin = db.session.get(Uzytkownik, dane_bazowe["admin_id"])
        admin.aktywne = False
        db.session.commit()

    assert klient.get("/api/v1/lokale", headers=hdr_admin).status_code == 401


def test_api_token_wygasa(app, klient, dane_bazowe):
    hdr_jan = _naglowek_tokenu(klient, "jan", "haslo_jan")
    app.config["API_TOKEN_WAZNOSC_S"] = 0
    time.sleep(1.1)
    assert klient.get("/api/v1/lokale", headers=hdr_jan).status_code == 401


def test_api_nie_akceptuje_sesji_przegladarkowej(klient, dane_bazowe, monkeypatch):
    monkeypatch.setattr(login_manager, "session_protection", None)
    with klient.session_transaction() as sesja:
        sesja["_user_id"] = str(dane_bazowe["jan_id"])
        sesja["_fresh"] = True

    assert klient.get("/").status_code == 200
    assert klient.get("/api/v1/lokale").status_code == 401


def test_api_lokale_crud_i_izolacja(app, klient, dane_bazowe):
    app.config["WTF_CSRF_ENABLED"] = True
    hdr_jan = _naglowek_tokenu(klient, "jan", "haslo_jan")
    hdr_admin = _naglowek_tokenu(klient, "admin", "haslo_admin")

    lista_jan = klient.get("/api/v1/lokale", headers=hdr_jan).get_json()["dane"]
    lista_admin = klient.get("/api/v1/lokale", headers=hdr_admin).get_json()["dane"]
    assert {l["id"] for l in lista_jan} == {dane_bazowe["mieszkanie_id"], dane_bazowe["garaz_id"]}
    assert len(lista_admin) == 3

    assert klient.get(f"/api/v1/lokale/{dane_bazowe['biuro_id']}", headers=hdr_jan).status_code == 404
    assert klient.delete(f"/api/v1/lokale/{dane_bazowe['biuro_id']}", headers=hdr_jan).status_code == 404
    assert klient.delete("/api/v1/lokale/99999999999999", headers=hdr_jan).status_code == 404
    assert klient.put(f"/api/v1/lokale/{dane_bazowe['mieszkanie_id']}", headers=hdr_jan).status_code == 405

    zle_pole = {
        "nazwa": "Nowy",
        "miasto": "Gdansk",
        "powierzchnia_m2": "30.00",
        "typ_ogrzewania": "prad",
        "wlasciciel_id": dane_bazowe["admin_id"],
    }
    assert klient.post("/api/v1/lokale", json=zle_pole, headers=hdr_jan).status_code == 400

    payload = {
        "nazwa": "Kawalerka",
        "miasto": "Gdansk",
        "powierzchnia_m2": "28.50",
        "typ_ogrzewania": "gaz",
        "szerokosc_geo": 54.35,
        "dlugosc_geo": 18.65,
    }
    r_utworz = klient.post("/api/v1/lokale", json=payload, headers=hdr_jan)
    assert r_utworz.status_code == 201
    dane = r_utworz.get_json()
    assert dane["powierzchnia_m2"] == "28.50"
    assert dane["wlasciciel"] == "jan"
    assert r_utworz.headers["Location"].endswith(f"/api/v1/lokale/{dane['id']}")

    assert klient.post("/api/v1/lokale", json=payload, headers=hdr_jan).status_code == 409
    assert klient.get(f"/api/v1/lokale/{dane['id']}", headers=hdr_jan).status_code == 200
    assert klient.delete(f"/api/v1/lokale/{dane['id']}", headers=hdr_jan).status_code == 204
    assert klient.get(f"/api/v1/lokale/{dane['id']}", headers=hdr_jan).status_code == 404


def test_api_odczyty_i_podsumowanie(app, klient, dane_bazowe):
    app.config["WTF_CSRF_ENABLED"] = True
    with app.app_context():
        jan = db.session.get(Uzytkownik, dane_bazowe["jan_id"])
        admin = db.session.get(Uzytkownik, dane_bazowe["admin_id"])
        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-01-15",
            "prad",
            "100.000",
            "80.00",
            temperatura_srednia="-1.50",
        )
        dodaj_odczyt(
            jan,
            dane_bazowe["mieszkanie_id"],
            "2026-02-15",
            "woda",
            "10.000",
            "120.00",
            temperatura_srednia="2.00",
        )
        odczyt_biura = dodaj_odczyt(
            admin,
            dane_bazowe["biuro_id"],
            "2026-01-15",
            "gaz",
            "50.000",
            "200.00",
            temperatura_srednia="-1.50",
        )
        odczyt_biura_id = odczyt_biura.id

    hdr_jan = _naglowek_tokenu(klient, "jan", "haslo_jan")
    hdr_admin = _naglowek_tokenu(klient, "admin", "haslo_admin")

    assert klient.get("/api/v1/odczyty").status_code == 401
    assert klient.get("/api/v1/podsumowanie").status_code == 401

    nowy = {
        "lokal_id": dane_bazowe["mieszkanie_id"],
        "data": "2026-03-15",
        "medium": "prad",
        "zuzycie": "120.500",
        "koszt": "95.40",
        "temperatura_srednia": "4.20",
    }
    r_add = klient.post("/api/v1/odczyty", json=nowy, headers=hdr_jan)
    assert r_add.status_code == 201
    dane_add = r_add.get_json()
    nowy_id = dane_add["id"]
    assert dane_add["zuzycie"] == "120.500"
    assert dane_add["koszt"] == "95.40"
    assert dane_add["zrodlo_pogody"] == "reczne"
    assert r_add.headers["Location"].endswith(f"/api/v1/odczyty/{nowy_id}")

    assert klient.post("/api/v1/odczyty", json=nowy, headers=hdr_jan).status_code == 409
    assert (
        klient.post(
            "/api/v1/odczyty",
            json={**nowy, "lokal_id": dane_bazowe["biuro_id"], "data": "2026-03-16"},
            headers=hdr_jan,
        ).status_code
        == 404
    )
    for zle_id in ("abc", True, 99999999999999):
        assert (
            klient.post("/api/v1/odczyty", json={**nowy, "lokal_id": zle_id}, headers=hdr_jan).status_code
            == 400
        )
    assert klient.post("/api/v1/odczyty", json={**nowy, "extra": 1}, headers=hdr_jan).status_code == 400

    lista_jan = klient.get("/api/v1/odczyty?na_strone=2&strona=1", headers=hdr_jan).get_json()
    assert lista_jan["razem"] == 3
    assert lista_jan["stron"] == 2
    assert len(lista_jan["dane"]) == 2
    assert klient.get("/api/v1/odczyty", headers=hdr_admin).get_json()["razem"] == 4
    assert klient.get("/api/v1/odczyty?sortuj=-koszt", headers=hdr_jan).get_json()["dane"][0]["koszt"] == "120.00"
    assert klient.get("/api/v1/odczyty?medium=prad&rok=2026", headers=hdr_jan).get_json()["razem"] == 2

    for zly_query in ("strona=0", "na_strone=999", "sortuj=drop", "medium=wegiel"):
        assert klient.get(f"/api/v1/odczyty?{zly_query}", headers=hdr_jan).status_code == 400

    assert klient.get(f"/api/v1/odczyty/{nowy_id}", headers=hdr_jan).status_code == 200
    assert klient.get(f"/api/v1/odczyty/{odczyt_biura_id}", headers=hdr_jan).status_code == 404
    assert klient.get("/api/v1/odczyty/99999999999999", headers=hdr_jan).status_code == 404

    p_jan = klient.get("/api/v1/podsumowanie", headers=hdr_jan).get_json()
    assert p_jan["suma_kosztow"] == "295.40"
    assert p_jan["liczba_odczytow"] == 3
    assert len(p_jan["lokale"]) == 2

    p_prad = klient.get("/api/v1/podsumowanie?medium=prad", headers=hdr_jan).get_json()
    assert p_prad["suma_kosztow"] == "175.40"
    assert p_prad["liczba_odczytow"] == 2
    assert len(p_prad["media"]) == 1
    mieszkanie_stat = next(w for w in p_prad["lokale"] if w["lokal_id"] == dane_bazowe["mieszkanie_id"])
    assert mieszkanie_stat["suma_zuzycia"] == "220.500"

    p_cudzy = klient.get(f"/api/v1/podsumowanie?lokal_id={dane_bazowe['biuro_id']}", headers=hdr_jan).get_json()
    assert p_cudzy["suma_kosztow"] == "0.00"
    assert p_cudzy["liczba_odczytow"] == 0
    assert p_cudzy["lokale"] == []
    assert p_cudzy["media"] == []

    p_admin = klient.get(f"/api/v1/podsumowanie?lokal_id={dane_bazowe['biuro_id']}", headers=hdr_admin).get_json()
    assert p_admin["suma_kosztow"] == "200.00"
    assert len(p_admin["lokale"]) == 1
    assert klient.get("/api/v1/podsumowanie?rok=9999", headers=hdr_jan).status_code == 400

    assert klient.delete(f"/api/v1/odczyty/{odczyt_biura_id}", headers=hdr_jan).status_code == 404
    assert klient.delete("/api/v1/odczyty/99999999999999", headers=hdr_jan).status_code == 404
    assert klient.delete(f"/api/v1/odczyty/{nowy_id}", headers=hdr_jan).status_code == 204
    assert klient.get(f"/api/v1/odczyty/{nowy_id}", headers=hdr_jan).status_code == 404