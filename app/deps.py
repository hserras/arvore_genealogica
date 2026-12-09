from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .models import User
from .web import Forbidden, NotAuthenticated, pw_fingerprint


def get_db(request: Request) -> Iterator[Session]:
    db = request.app.state.db.session_factory()
    try:
        yield db
    finally:
        db.close()


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    user_id = request.session.get("uid")
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active or request.session.get("pw") != pw_fingerprint(user.password_hash):
        if user_id:
            request.session.pop("uid", None)
            request.session.pop("pw", None)
        user = None
    request.state.user = user
    db.info["actor"] = (user.id, user.username) if user else None
    return user


def require_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise NotAuthenticated()
    return user


def require_role(minimum: str):
    def dependency(user: User = Depends(require_user)) -> User:
        if not user.has_role(minimum):
            raise Forbidden("role")
        return user

    return dependency
