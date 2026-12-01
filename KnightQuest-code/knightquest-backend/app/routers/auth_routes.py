"""Diagram step 1.0: verify credentials."""
import hmac
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import config
from ..auth import create_token, current_user
from ..database import get_db
from ..models import User
from ..schemas import LoginRequest, LoginResponse, UserOut

router = APIRouter(prefix="/auth", tags=["1.0 Login"])

# A wrong admin password waits this long before answering, so guessing is slow.
WRONG_PASSWORD_DELAY_S = 1.0


@router.post("/login", response_model=LoginResponse, summary="Log in (MOCK of school sign-on)",
             responses={401: {"description": "Unknown user, or the admin password is missing or wrong"}})
def login(body: LoginRequest, db: Session = Depends(get_db)):
    """Demo users: student1, faculty1, admin1. No password in the beta, except that admins
    need the admin password when the server has one (tools/demo_server.py --online sets it)."""
    user = db.query(User).filter(User.username == body.username).first()
    if user is None:
        raise HTTPException(401, "Unknown user")
    if user.role == "admin" and config.ADMIN_PASSWORD:
        if not body.password:
            return _password_needed(f"{user.username} needs a password.")
        if not hmac.compare_digest(body.password.encode(), config.ADMIN_PASSWORD.encode()):
            time.sleep(WRONG_PASSWORD_DELAY_S)
            return _password_needed("Wrong password.")
    return LoginResponse(access_token=create_token(user), role=user.role, display_name=user.display_name)


def _password_needed(message: str) -> JSONResponse:
    # password_required tells the web app to show its password box.
    return JSONResponse(status_code=401, content={"detail": message, "password_required": True})


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
