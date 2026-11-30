"""Manipulation records for inserts and sealed dough preparation."""
from typing import Annotated

from pydantic import BaseModel,Field,StringConstraints
from core.errors import DomainError

Code=Annotated[str,StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9-]{2,35}$")]
Label=Annotated[str,StringConstraints(strip_whitespace=True,min_length=3,max_length=120)]


class MoldInput(BaseModel):
    code:Code
    label:Label
    mold_family:Code


class DoughInput(BaseModel):
    code:Code
    knead_slip:Code
    rested_minutes:int=Field(ge=1,le=720,strict=True)


def add_mold(conn,data):
    return conn.execute("INSERT INTO press_inserts(code,label,mold_family) VALUES (%s,%s,%s) RETURNING *",
                        (data.code,data.label,data.mold_family)).fetchone()


def add_dough(conn,data):
    return conn.execute("INSERT INTO dough_batches(code,knead_slip,rested_minutes) VALUES (%s,%s,%s) RETURNING *",
                        (data.code,data.knead_slip,data.rested_minutes)).fetchone()


def dough(conn,code):
    row=conn.execute("SELECT * FROM dough_batches WHERE code=%s",(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Dough lot seal not registered")
    return row
