"""Pair-first press workflow: register pairs, record arm judgments, redo."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import pair_book, round_book
from domain.workshop_catalog import Code

router = APIRouter(prefix="/rounds/{code}/pairs", tags=["Same-dough pair registration"])


@router.post("", status_code=201)
def register(code: Code, data: pair_book.PairRegisterInput,
             user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        row = round_book.fetch(conn, code, lock=True, phase="collecting")
        return pair_book.register(conn, row, data, user["username"])


@router.get("")
def list_pairs(code: Code, _user=Depends(allow())):
    with transaction() as conn:
        round_book.fetch(conn, code)
        return {"pairs": pair_book.list_pairs(conn, code)}


@router.get("/{pair_code}")
def detail(code: Code, pair_code: Code, _user=Depends(allow())):
    with transaction() as conn:
        round_book.fetch(conn, code)
        return pair_book.detail(conn, pair_code, round_code=code)


@router.post("/{pair_code}/pieces", status_code=201)
def attach_pieces(code: Code, pair_code: Code, data: pair_book.PairPiecesInput,
                  user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        row = round_book.fetch(conn, code, lock=True, phase="collecting")
        return pair_book.attach(conn, row, pair_code, data, user["username"])


@router.post("/{pair_code}/outcomes", status_code=201)
@router.post("/{pair_code}/press", status_code=201)
def record_outcome(code: Code, pair_code: Code, data: pair_book.PairOutcomeInput,
                   _user=Depends(allow("operator"))):
    with transaction() as conn:
        row = round_book.fetch(conn, code, lock=True, phase="collecting")
        return pair_book.record_outcome(conn, row, pair_code, data)


@router.post("/{pair_code}/redo", status_code=201)
def redo(code: Code, pair_code: Code, data: pair_book.RedoInput | None = None,
         user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        # Locking the round serializes simultaneous redo applications for the
        # same pair; grant_redo also locks the original pair row and the
        # partial unique index is the database-level backstop.
        row = round_book.fetch(conn, code, lock=True, phase="collecting")
        return pair_book.grant_redo(
            conn, row, pair_code, user["username"],
            note=data.note if data else None,
            pieces=data.pieces if data else None,
        )
