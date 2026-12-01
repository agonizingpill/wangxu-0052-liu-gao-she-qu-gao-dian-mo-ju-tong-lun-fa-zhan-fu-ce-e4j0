"""Capture actual removals, validating each piece belongs to its assigned arm and gram band.

Piece refs that were pre-registered as members of a pair are routed through the
pair lifecycle (the second judgment completes the pair; records for voided pairs
are archived). Unpaired tray batches remain supported as legacy observations but
do not themselves form valid comparison pairs.
"""
from enum import StrEnum
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain import pair_book,study_registry,workshop_catalog as cat


class Arm(StrEnum):
    baseline="baseline"
    candidate="candidate"


class Piece(BaseModel):
    ref:cat.Code
    mass_g:int=Field(ge=1,le=2000,strict=True)
    stuck:bool


class Tray(BaseModel):
    dough:cat.Code
    mold:cat.Code
    band:cat.Code
    arm:Arm
    pieces:list[Piece]=Field(min_length=1,max_length=60)


def record(conn,row,data):
    if data.dough!=row["dough"]:
        raise DomainError(409,"Sample dough seal differs from this matched trial round")
    study=study_registry.study(conn,row["study"])
    mold=study["baseline"] if data.arm==Arm.baseline else study["alternative"]
    if mold!=data.mold:
        raise DomainError(409,"Press insert does not belong to the claimed comparison arm")
    band=next((b for b in study_registry.bands(conn,row["study"]) if b["code"]==data.band),None)
    if band is None or any(not band["min_g"]<=p.mass_g<=band["max_g"] for p in data.pieces):
        raise DomainError(409,"Weigh each piece inside the enrolled gram band")
    routed=0
    archived=0
    for p in data.pieces:
        existing=conn.execute("SELECT * FROM trial_pieces WHERE ref=%s FOR UPDATE",(p.ref,)).fetchone()
        if existing is not None and existing["pair_code"] is not None:
            if existing["round_code"]!=row["code"] or existing["band"]!=data.band or existing["arm"]!=data.arm.value:
                raise DomainError(409,"Registered pair piece does not match the claimed tray band/arm")
            outcome=pair_book.PairOutcomeInput(arm=Arm(existing["arm"]),stuck=p.stuck)
            result=pair_book.record_outcome(conn,row,existing["pair_code"],outcome)
            routed+=1
            if result.get("archived"):
                archived+=1
            continue
        if existing is not None:
            raise DomainError(409,f"Sample ref {p.ref} is already registered without a pair")
        conn.execute(
            "INSERT INTO trial_pieces(ref,round_code,study,band,arm,mold,mass_g,stuck) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (p.ref,row["code"],row["study"],data.band,data.arm.value,data.mold,p.mass_g,p.stuck),
        )
    return {"registered":len(data.pieces),"routed_to_pairs":routed,"archived":archived,
            "band":data.band,"arm":data.arm.value}


def counts(conn,code):
    return conn.execute(
        "SELECT band,arm,count(*) AS total,count(*) FILTER (WHERE stuck) AS stuck "
        "FROM trial_pieces WHERE round_code=%s GROUP BY band,arm ORDER BY band,arm",(code,),
    ).fetchall()
