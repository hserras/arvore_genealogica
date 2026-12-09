from fastapi import APIRouter, Depends, Request

from ..deps import require_user
from ..models import User
from ..web import render

router = APIRouter()


@router.get("/")
def home(request: Request, user: User = Depends(require_user)):
    return render(request, "home.html", user=user)


@router.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}
