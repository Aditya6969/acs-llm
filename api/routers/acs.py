from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api import acs_store
from pipeline.schema import AreaOfOperation, Element, Task

router = APIRouter(prefix="/acs", tags=["acs"])


@router.get("/areas", response_model=list[AreaOfOperation])
def list_areas():
    return acs_store.get_areas()


@router.get("/tasks/{task_code}", response_model=Task)
def get_task(task_code: str):
    task = acs_store.get_task(task_code)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Unknown task code: {task_code}")
    return task


@router.get("/elements/{element_code}", response_model=Element)
def get_element(element_code: str):
    element = acs_store.get_element(element_code)
    if element is None:
        raise HTTPException(status_code=404, detail=f"Unknown element code: {element_code}")
    return element
