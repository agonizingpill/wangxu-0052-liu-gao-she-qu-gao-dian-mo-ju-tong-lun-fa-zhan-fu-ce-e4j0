"""Check the actual clean insert and observe the established release timing."""
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain import matched_estimation,study_registry,workshop_catalog as cat


class WitnessInput(BaseModel):
    dough:cat.Code
    mold:cat.Code
    photo_ref:cat.Code
    actual_seconds:int=Field(ge=1,le=180,strict=True)
    clean_face:bool


class ReleaseInput(BaseModel):
    card_ref:cat.Code


def record(conn,row,data,actor):
    study=study_registry.study(conn,row["study"])
    if (row["dough"],study["alternative"])!=(data.dough,data.mold):
        raise DomainError(409,"Release witness needs the same dough seal and candidate insert")
    return conn.execute(
        "INSERT INTO press_witnesses(round_code,photo_ref,actual_seconds,clean_face,observed_by) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING *",(row["code"],data.photo_ref,data.actual_seconds,data.clean_face,actor),
    ).fetchone()


def release(conn,row,data,actor):
    code=row["code"]
    proof=conn.execute("SELECT * FROM press_witnesses WHERE round_code=%s",(code,)).fetchone()
    study=study_registry.study(conn,row["study"])
    if proof is None or not proof["clean_face"] or abs(proof["actual_seconds"]-study["release_seconds"])>2:
        raise DomainError(409,"Release needs independently witnessed clean insert and actual demolding timing")
    if min(item["wins_probability"] for item in matched_estimation.results(conn,code))<.80:
        raise DomainError(409,"Candidate improvement is not established in every enrolled mass band")
    card=conn.execute(
        "INSERT INTO insert_releases(round_code,card_ref,released_by) VALUES (%s,%s,%s) RETURNING *",
        (code,data.card_ref,actor),
    ).fetchone()
    conn.execute("UPDATE pressing_rounds SET phase='released' WHERE code=%s",(code,))
    return card
