from functools import wraps

from flask import abort, current_app
from flask_login import current_user

from app.models import DOSTEPNE_ROLE


def wymaga_roli(*role):
    if not role or any(rola not in DOSTEPNE_ROLE for rola in role):
        raise ValueError("Podano pustą lub nieznaną rolę w wymaga_roli.")

    def dekorator(funkcja):
        @wraps(funkcja)
        def opakowanie(*args, **kwargs):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            if not current_user.ma_role(*role):
                abort(403)
            return funkcja(*args, **kwargs)

        return opakowanie

    return dekorator