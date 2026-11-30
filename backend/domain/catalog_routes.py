"""Register mold inserts, known dough lots and test protocol."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain import study_registry,workshop_catalog as cat

router=APIRouter(tags=["Mold press master records"])


@router.post("/molds",status_code=201)
def mold(data:cat.MoldInput,_user=Depends(allow("admin"))):
    with transaction() as conn:
        return cat.add_mold(conn,data)


@router.post("/dough",status_code=201)
def dough(data:cat.DoughInput,_user=Depends(allow("admin","operator"))):
    with transaction() as conn:
        return cat.add_dough(conn,data)


@router.post("/studies",status_code=201)
def study(data:study_registry.StudyInput,_user=Depends(allow("admin"))):
    with transaction() as conn:
        return study_registry.add(conn,data)


@router.get("/studies/{code}")
def details(code:cat.Code,_user=Depends(allow())):
    with transaction() as conn:
        return {"study":study_registry.study(conn,code),"bands":study_registry.bands(conn,code)}
