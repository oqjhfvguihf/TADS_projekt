from flask import flash, jsonify, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError

from app.extensions import db, login_manager


def _czy_zadanie_api():
    return request.path == "/api" or request.path.startswith("/api/")


def _odpowiedz_bledu(kod, tytul, opis):
    if _czy_zadanie_api():
        return jsonify({"blad": opis, "kod": kod}), kod
    return render_template("bledy/blad.html", kod=kod, tytul=tytul, opis=opis), kod


def zarejestruj_bledy(app):
    @login_manager.unauthorized_handler
    def brak_autoryzacji():
        if _czy_zadanie_api():
            return jsonify({"blad": "Wymagane logowanie.", "kod": 401}), 401
        flash(login_manager.login_message, login_manager.login_message_category)
        if request.method == "GET":
            cel = request.full_path if request.query_string else request.path
            return redirect(url_for(login_manager.login_view, next=cel))
        return redirect(url_for(login_manager.login_view))

    @app.errorhandler(CSRFError)
    def blad_csrf(_blad):
        return _odpowiedz_bledu(
            400,
            "Błąd bezpieczeństwa formularza",
            "Token bezpieczeństwa wygasł lub jest niepoprawny. Odśwież stronę i spróbuj ponownie.",
        )

    @app.errorhandler(400)
    def blad_400(_blad):
        return _odpowiedz_bledu(400, "Nieprawidłowe żądanie", "Przesłane dane są niepoprawne.")

    @app.errorhandler(401)
    def blad_401(_blad):
        return _odpowiedz_bledu(401, "Wymagane logowanie", "Zaloguj się, aby uzyskać dostęp.")

    @app.errorhandler(403)
    def blad_403(_blad):
        return _odpowiedz_bledu(403, "Brak uprawnień", "Nie masz uprawnień do tego zasobu.")

    @app.errorhandler(404)
    def blad_404(_blad):
        return _odpowiedz_bledu(404, "Nie znaleziono strony", "Żądany zasób nie istnieje.")

    @app.errorhandler(405)
    def blad_405(_blad):
        return _odpowiedz_bledu(405, "Niedozwolona metoda", "Użyta metoda HTTP jest niedozwolona dla tego adresu.")

    @app.errorhandler(413)
    def blad_413(_blad):
        return _odpowiedz_bledu(413, "Plik jest za duży", "Przesłany plik przekracza dozwolony rozmiar.")

    @app.errorhandler(500)
    def blad_500(_blad):
        db.session.rollback()
        return _odpowiedz_bledu(500, "Błąd serwera", "Wystąpił nieoczekiwany błąd. Spróbuj ponownie później.")