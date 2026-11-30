"""Bind a trial round to the actual dough seal and preserve contamination events."""
from pydantic import BaseModel
from core.errors import DomainError
from domain import study_registry,workshop_catalog as cat


class RoundInput(BaseModel):
    code:cat.Code
    study:cat.Code
    dough:cat.Code


class BreakInput(BaseModel):
    mixed_with:cat.Code
    witness_note:cat.Label


def fetch(conn,code,*,lock=False,phase=None):
    suffix=" FOR UPDATE" if lock else " FOR SHARE"
    row=conn.execute("SELECT * FROM pressing_rounds WHERE code=%s"+suffix,(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Press round not found")
    if phase is not None and row["phase"]!=phase:
        raise DomainError(409,f"Press round must be {phase}")
    return row


def open_round(conn,data):
    study_registry.study(conn,data.study)
    cat.dough(conn,data.dough)
    return conn.execute("INSERT INTO pressing_rounds(code,study,dough) VALUES (%s,%s,%s) RETURNING *",
                        (data.code,data.study,data.dough)).fetchone()


def void(conn,row,data,actor):
    if row["phase"] in {"void","released"} or row["dough"]==data.mixed_with:
        raise DomainError(409,"Only a live round with a different dough lot can be marked contaminated")
    cat.dough(conn,data.mixed_with)
    event=conn.execute(
        "INSERT INTO round_breaks(round_code,mixed_with,witness_note,observed_by) VALUES (%s,%s,%s,%s) RETURNING *",
        (row["code"],data.mixed_with,data.witness_note,actor),
    ).fetchone()
    conn.execute("UPDATE pressing_rounds SET phase='void' WHERE code=%s",(row["code"],))
    return event
