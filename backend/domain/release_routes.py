"""Compare matched defects, capture witnessed conditions and issue a signed insert card."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import matched_estimation,release_witnesses,round_book,workshop_catalog as cat

router=APIRouter(prefix="/rounds/{code}",tags=["Demolding evidence and signed insert release"])


@router.post("/compare",status_code=202)
def compare(code:cat.Code,_user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        row=round_book.fetch(conn,code,lock=True,phase="collecting")
        return matched_estimation.prepare(conn,row)


@router.get("/compare")
def results(code:cat.Code,_user=Depends(allow())):
    with transaction() as conn:
        row=round_book.fetch(conn,code)
        return {"valid":row["phase"] in {"scored","released"},"bands":matched_estimation.results(conn,code)}


@router.post("/witness",status_code=201)
def witness(code:cat.Code,data:release_witnesses.WitnessInput,user=Depends(allow("operator"))):
    with transaction() as conn:
        return release_witnesses.record(conn,round_book.fetch(conn,code,lock=True,phase="scored"),data,user["username"])


@router.post("/release",status_code=201)
def release(code:cat.Code,data:release_witnesses.ReleaseInput,user=Depends(allow("admin"))):
    with transaction() as conn:
        return release_witnesses.release(conn,round_book.fetch(conn,code,lock=True,phase="scored"),data,user["username"])


@router.get("/release")
def retrieve(code:cat.Code,_user=Depends(allow())):
    with transaction() as conn:
        round_book.fetch(conn,code)
        card=conn.execute("SELECT * FROM insert_releases WHERE round_code=%s",(code,)).fetchone()
        if card is None:
            raise DomainError(404,"Insert card has not been issued")
        return card
