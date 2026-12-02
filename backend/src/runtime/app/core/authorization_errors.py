"""Keep client-facing missing resources indistinguishable while recording actual refusals."""
from fastapi import HTTPException


class AuthorizationRefusal(HTTPException):
    """A policy or ownership decision has refused access to the requested operation."""


def scoped_lookup_error(db, column, value):
    # Only test existence. Never retrieve or include another tenant's data in the response.
    exists = db.query(column).filter(column == value).first()
    if exists:
        return AuthorizationRefusal(404, "Not found")
    return HTTPException(404, "Not found")
