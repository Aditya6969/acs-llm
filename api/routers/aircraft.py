from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api import aircraft_store
from api.auth import get_current_user
from api.db import get_db
from api.models import User

router = APIRouter(prefix="/aircraft", tags=["aircraft"])


class AircraftProfileSummary(BaseModel):
    id: str
    display_name: str


class AircraftSelection(BaseModel):
    aircraft_profile_id: str | None


class SetAircraftSelection(BaseModel):
    aircraft_profile_id: str


@router.get("/profiles", response_model=list[AircraftProfileSummary])
def list_profiles():
    return aircraft_store.list_profiles()


@router.get("/me", response_model=AircraftSelection)
def get_my_selection(user: User = Depends(get_current_user)):
    return AircraftSelection(aircraft_profile_id=user.aircraft_profile_id)


@router.patch("/me", response_model=AircraftSelection)
def set_my_selection(
    body: SetAircraftSelection,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not aircraft_store.is_valid_selection(body.aircraft_profile_id):
        raise HTTPException(status_code=404, detail=f"Unknown aircraft_profile_id: {body.aircraft_profile_id}")
    # Update via `db` directly rather than mutating `user` -- don't depend on
    # get_current_user's own db session being the same instance as this one.
    db.query(User).filter(User.id == user.id).update({"aircraft_profile_id": body.aircraft_profile_id})
    db.commit()
    return AircraftSelection(aircraft_profile_id=body.aircraft_profile_id)
