"""상태 확인 (공용)."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_db

router = APIRouter(route_class=TransactionalRoute, tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok", "notice": "SIMULATION / NOT FOR REGULATORY USE"}
