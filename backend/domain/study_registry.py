"""Configure a fair reference/test insert pair and explicit gram bands."""
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain.workshop_catalog import Code


class BandInput(BaseModel):
    code:Code
    min_g:int=Field(ge=1,le=2000,strict=True)
    max_g:int=Field(ge=1,le=2000,strict=True)


class StudyInput(BaseModel):
    code:Code
    alternative:Code
    baseline:Code
    release_seconds:int=Field(ge=1,le=180,strict=True)
    mass_bands:list[BandInput]=Field(min_length=1,max_length=6)


def study(conn,code):
    row=conn.execute("SELECT * FROM release_studies WHERE code=%s",(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Insert release study not registered")
    return row


def bands(conn,code):
    return conn.execute("SELECT * FROM mass_bands WHERE study=%s ORDER BY min_g,code",(code,)).fetchall()


def add(conn,data):
    inserts=conn.execute("SELECT * FROM press_inserts WHERE code=ANY(%s)",([data.alternative,data.baseline],)).fetchall()
    if len(inserts)!=2 or inserts[0]["mold_family"]!=inserts[1]["mold_family"]:
        raise DomainError(409,"Use two distinct inserts for the same mold family")
    ordered=sorted(data.mass_bands,key=lambda item:item.min_g)
    if any(b.min_g>b.max_g for b in ordered) or any(a.max_g>=b.min_g for a,b in zip(ordered,ordered[1:])):
        raise DomainError(409,"Use disjoint valid gram bands")
    rec=conn.execute(
        "INSERT INTO release_studies(code,alternative,baseline,release_seconds) VALUES (%s,%s,%s,%s) RETURNING *",
        (data.code,data.alternative,data.baseline,data.release_seconds),
    ).fetchone()
    for b in ordered:
        conn.execute("INSERT INTO mass_bands(study,code,min_g,max_g) VALUES (%s,%s,%s,%s)",
                     (data.code,b.code,b.min_g,b.max_g))
    return rec
