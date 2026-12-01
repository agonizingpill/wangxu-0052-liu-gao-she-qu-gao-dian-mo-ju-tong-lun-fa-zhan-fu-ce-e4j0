"""Open matched comparison rounds and capture real press tray outcomes."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain import pair_book, round_book, tray_samples, workshop_catalog as cat

router=APIRouter(prefix="/rounds",tags=["Same-dough paired press rounds"])


@router.post("",status_code=201)
def start(data:round_book.RoundInput,_user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return round_book.open_round(conn,data)


@router.get("/{code}")
def detail(code:cat.Code,_user=Depends(allow())):
    with transaction() as conn:
        round_row=round_book.fetch(conn,code)
        invalid=conn.execute("SELECT * FROM round_breaks WHERE round_code=%s",(code,)).fetchone()
        return {"round":round_row,"sample_counts":tray_samples.counts(conn,code),
                "pair_summary":pair_book.summary(conn,code),"contamination":invalid}


@router.post("/{code}/trays",status_code=201)
def record(code:cat.Code,data:tray_samples.Tray,_user=Depends(allow("operator"))):
    with transaction() as conn:
        row=round_book.fetch(conn,code,lock=True,phase="collecting")
        return tray_samples.record(conn,row,data)


@router.post("/{code}/contamination",status_code=201)
def void(code:cat.Code,data:round_book.BreakInput,user=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return round_book.void(conn,round_book.fetch(conn,code,lock=True),data,user["username"])
