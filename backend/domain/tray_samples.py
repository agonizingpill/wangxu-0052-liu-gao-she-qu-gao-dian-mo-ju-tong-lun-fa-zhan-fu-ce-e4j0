"""Capture actual removals, validating each piece belongs to its assigned arm and gram band."""
from enum import StrEnum
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain import study_registry, workshop_catalog as cat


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
    for p in data.pieces:
        conn.execute(
            "INSERT INTO trial_pieces(ref,round_code,study,band,arm,mold,mass_g,stuck) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (p.ref,row["code"],row["study"],data.band,data.arm.value,data.mold,p.mass_g,p.stuck),
        )
    return {"registered":len(data.pieces),"band":data.band,"arm":data.arm.value}


def counts(conn,code):
    return conn.execute(
        "SELECT band,arm,count(*) AS total,count(*) FILTER (WHERE stuck) AS stuck "
        "FROM trial_pieces WHERE round_code=%s GROUP BY band,arm ORDER BY band,arm",(code,),
    ).fetchall()
