"""Register same-dough/same-gram pairs and govern interruption redos.

The operating rule is pair-first:

* Two pieces from the round's dough seal and one enrolled gram band are
  registered as a pair before pressing; one piece is pressed with the study
  baseline insert and the other with the candidate insert.
* A pair reaches ``complete`` only once both arm judgments are recorded. Only
  complete pairs are valid for the per-band comparison.
* If a pair was interrupted after zero/one press, a redo application voids the
  original pair (its records are archived, including late slips) and issues
  exactly one replacement pair. Concurrent applications for the same original
  collapse to the same replacement thanks to the row lock on the original pair
  and the partial unique index on ``press_pairs.redo_of``.
"""
from enum import StrEnum

from pydantic import BaseModel, Field

from core.errors import DomainError
from domain import study_registry
from domain.workshop_catalog import Code, Label


class Arm(StrEnum):
    baseline = "baseline"
    candidate = "candidate"


class PairPieceInput(BaseModel):
    ref: Code
    mass_g: int = Field(ge=1, le=2000, strict=True)
    arm: Arm


class PairRegisterInput(BaseModel):
    code: Code | None = None
    band: Code
    dough: Code | None = None
    # When set, this registration is the replacement for an interrupted pair.
    redo_of: Code | None = None
    note: Label | None = Field(default=None, max_length=120)
    pieces: list[PairPieceInput] = Field(min_length=2, max_length=2)


class PairOutcomeInput(BaseModel):
    arm: Arm
    stuck: bool


class RedoInput(BaseModel):
    note: Label | None = Field(default=None, max_length=120)
    # The two new weighed pieces taken for the redo. When omitted the issued
    # replacement pair is attached afterwards via the pieces endpoint.
    pieces: list[PairPieceInput] | None = Field(default=None, min_length=2, max_length=2)


class PairPiecesInput(BaseModel):
    pieces: list[PairPieceInput] = Field(min_length=2, max_length=2)


def new_pair_code() -> str:
    import secrets

    return "PAIR-" + secrets.token_hex(6).upper()


def fetch_pair(conn, code, *, round_code=None, lock=False):
    sql = "SELECT * FROM press_pairs WHERE code=%s"
    params = [code]
    if round_code is not None:
        sql += " AND round_code=%s"
        params.append(round_code)
    if lock:
        sql += " FOR UPDATE"
    row = conn.execute(sql, params).fetchone()
    if row is None:
        raise DomainError(404, "Registered pair not found")
    return row


def pieces_view(conn, pair_code):
    return conn.execute(
        "SELECT ref, pair_code, arm, mold, mass_g, stuck, outcome_at, "
        "archived, archive_reason "
        "FROM trial_pieces WHERE pair_code=%s ORDER BY arm",
        (pair_code,),
    ).fetchall()


def applications_view(conn, pair_code):
    return conn.execute(
        "SELECT id, pair_code, requested_by, note, replacement_code, requested_at "
        "FROM pair_redo_applications WHERE pair_code=%s ORDER BY id",
        (pair_code,),
    ).fetchall()


def detail(conn, code, *, round_code=None):
    pair = fetch_pair(conn, code, round_code=round_code)
    return {
        "pair": pair,
        "pieces": pieces_view(conn, code),
        "redo_applications": applications_view(conn, code),
    }


def list_pairs(conn, round_code):
    pairs = conn.execute(
        "SELECT * FROM press_pairs WHERE round_code=%s ORDER BY created_at, code",
        (round_code,),
    ).fetchall()
    result = []
    for pair in pairs:
        result.append({
            "pair": pair,
            "pieces": pieces_view(conn, pair["code"]),
            "redo_applications": applications_view(conn, pair["code"]),
        })
    return result


def summary(conn, round_code):
    return conn.execute(
        "SELECT band, "
        "count(*) AS pairs_total, "
        "count(*) FILTER (WHERE status='open') AS open_pairs, "
        "count(*) FILTER (WHERE status='complete') AS complete_pairs, "
        "count(*) FILTER (WHERE status='void') AS void_pairs "
        "FROM press_pairs WHERE round_code=%s GROUP BY band ORDER BY band",
        (round_code,),
    ).fetchall()


def _band_and_study(conn, row, band_code):
    study = study_registry.study(conn, row["study"])
    band = next((b for b in study_registry.bands(conn, row["study"]) if b["code"] == band_code), None)
    if band is None:
        raise DomainError(409, f"Gram band {band_code} is not enrolled in study {row['study']}")
    return study, band


def _validate_pair_pieces(conn, row, band, pieces, *, dough=None):
    if dough is not None and dough != row["dough"]:
        raise DomainError(409, "Pair dough seal differs from this matched trial round")
    arms = sorted(p.arm.value for p in pieces)
    if arms != [Arm.baseline.value, Arm.candidate.value]:
        raise DomainError(409, "A registered pair needs exactly one baseline and one candidate piece")
    refs = [p.ref for p in pieces]
    if len(set(refs)) != 2:
        raise DomainError(409, "The two pieces of a pair need distinct sample refs")
    used = conn.execute("SELECT ref FROM trial_pieces WHERE ref = ANY(%s)", (refs,)).fetchall()
    if used:
        raise DomainError(409, f"Sample ref {used[0]['ref']} is already registered")
    for piece in pieces:
        if not band["min_g"] <= piece.mass_g <= band["max_g"]:
            raise DomainError(
                409,
                f"Piece {piece.ref} weighs {piece.mass_g} g, outside band "
                f"{band['code']} ({band['min_g']}-{band['max_g']} g)",
            )


def _insert_pair_rows(conn, row, code, band_code, dough, actor, pieces, *, redo_of=None, note=None):
    study, _band = _band_and_study(conn, row, band_code)
    pair = conn.execute(
        "INSERT INTO press_pairs(code, round_code, study, band, dough, status, "
        "redo_of, created_by, note) "
        "VALUES (%s,%s,%s,%s,%s,'open',%s,%s,%s) RETURNING *",
        (code, row["code"], row["study"], band_code, dough, redo_of, actor, note),
    ).fetchone()
    for piece in pieces:
        mold = study["baseline"] if piece.arm == Arm.baseline else study["alternative"]
        conn.execute(
            "INSERT INTO trial_pieces(ref, round_code, study, band, arm, mold, "
            "mass_g, stuck, pair_code) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,NULL,%s)",
            (piece.ref, row["code"], row["study"], band_code, piece.arm.value,
             mold, piece.mass_g, code),
        )
    return pair


def _record_application(conn, original_code, actor, note, replacement_code):
    application = conn.execute(
        "INSERT INTO pair_redo_applications(pair_code, requested_by, note, replacement_code) "
        "VALUES (%s,%s,%s,%s) RETURNING *",
        (original_code, actor, note, replacement_code),
    ).fetchone()
    return application


def grant_redo(conn, row, original_code, actor, *, note=None, pieces=None, new_code=None):
    """Void an interrupted pair and issue exactly one replacement pair.

    Safe under concurrent applications: the original pair row is locked and a
    partial unique index guarantees a single replacement per original. A
    repeated application returns the already issued replacement.
    """
    original = fetch_pair(conn, original_code, round_code=row["code"], lock=True)

    existing = conn.execute(
        "SELECT * FROM press_pairs WHERE redo_of=%s ORDER BY created_at, code LIMIT 1",
        (original_code,),
    ).fetchone()
    application = _record_application(conn, original_code, actor, note,
                                     existing["code"] if existing else None)
    if existing is not None:
        return {
            "created": False,
            "pair": existing,
            "application": application,
            "pieces": pieces_view(conn, existing["code"]),
        }

    if original["status"] == "complete":
        raise DomainError(409, "Pair already has both demold judgments and is complete")
    recorded = conn.execute(
        "SELECT count(*) AS n FROM trial_pieces WHERE pair_code=%s AND stuck IS NOT NULL",
        (original_code,),
    ).fetchone()["n"]
    if recorded >= 2:
        raise DomainError(409, "Pair already has both demold judgments and is complete")

    # Void the interrupted original and keep all of its records as archive only.
    conn.execute(
        "UPDATE press_pairs SET status='void', "
        "void_reason=COALESCE(void_reason,'interrupted-pair-redo'), voided_at=now() "
        "WHERE code=%s",
        (original_code,),
    )
    conn.execute(
        "UPDATE trial_pieces SET archived=true, archive_reason='superseded-by-redo' "
        "WHERE pair_code=%s AND archived=false",
        (original_code,),
    )

    code = new_code or new_pair_code()
    if pieces is not None:
        _study, band = _band_and_study(conn, row, original["band"])
        _validate_pair_pieces(conn, row, band, pieces, dough=row["dough"])
        replacement = _insert_pair_rows(
            conn, row, code, original["band"], row["dough"], actor, pieces,
            redo_of=original_code, note=note,
        )
    else:
        replacement = conn.execute(
            "INSERT INTO press_pairs(code, round_code, study, band, dough, status, "
            "redo_of, created_by, note) "
            "VALUES (%s,%s,%s,%s,%s,'open',%s,%s,%s) RETURNING *",
            (code, row["code"], row["study"], original["band"], row["dough"],
             original_code, actor, note),
        ).fetchone()

    conn.execute(
        "UPDATE pair_redo_applications SET replacement_code=%s WHERE id=%s",
        (code, application["id"]),
    )
    application = conn.execute(
        "SELECT * FROM pair_redo_applications WHERE id=%s", (application["id"],),
    ).fetchone()
    return {
        "created": True,
        "pair": replacement,
        "application": application,
        "pieces": pieces_view(conn, code),
    }


def register(conn, row, data, actor):
    if data.redo_of is not None:
        return grant_redo(
            conn, row, data.redo_of, actor,
            note=data.note, pieces=data.pieces, new_code=data.code,
        )

    _study, band = _band_and_study(conn, row, data.band)
    _validate_pair_pieces(conn, row, band, data.pieces, dough=data.dough)
    code = data.code or new_pair_code()
    if conn.execute("SELECT 1 FROM press_pairs WHERE code=%s", (code,)).fetchone():
        raise DomainError(409, f"Pair code {code} is already registered")
    pair = _insert_pair_rows(conn, row, code, data.band, row["dough"], actor,
                             data.pieces, note=data.note)
    return {"created": True, "pair": pair, "pieces": pieces_view(conn, code)}


def attach(conn, row, pair_code, data, actor):
    """Attach the two weighed pieces to a shell pair issued by a redo."""
    pair = fetch_pair(conn, pair_code, round_code=row["code"], lock=True)
    if pair["status"] != "open":
        raise DomainError(409, "Only an open pair can receive registered pieces")
    existing = conn.execute(
        "SELECT count(*) AS n FROM trial_pieces WHERE pair_code=%s", (pair_code,),
    ).fetchone()["n"]
    if existing:
        raise DomainError(409, "Pair already has its two registered pieces")
    _study, band = _band_and_study(conn, row, pair["band"])
    _validate_pair_pieces(conn, row, band, data.pieces, dough=pair["dough"])
    study = study_registry.study(conn, row["study"])
    for piece in data.pieces:
        mold = study["baseline"] if piece.arm == Arm.baseline else study["alternative"]
        conn.execute(
            "INSERT INTO trial_pieces(ref, round_code, study, band, arm, mold, "
            "mass_g, stuck, pair_code) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,NULL,%s)",
            (piece.ref, row["code"], row["study"], pair["band"], piece.arm.value,
             mold, piece.mass_g, pair_code),
        )
    return {"pair": pair, "pieces": pieces_view(conn, pair_code), "created": True}


def record_outcome(conn, row, pair_code, data, actor=None):
    """Record one arm's demold/stick judgment for a registered pair.

    Judgments arriving for a voided (redone) pair are still persisted but flagged
    archived; they never advance the pair or enter comparison counts.
    """
    pair = fetch_pair(conn, pair_code, round_code=row["code"], lock=True)
    piece = conn.execute(
        "SELECT * FROM trial_pieces WHERE pair_code=%s AND arm=%s FOR UPDATE",
        (pair_code, data.arm.value),
    ).fetchone()
    if piece is None:
        raise DomainError(409, f"Pair {pair_code} has no registered {data.arm.value} piece")

    if pair["status"] == "void":
        updated = conn.execute(
            "UPDATE trial_pieces SET stuck=%s, outcome_at=now(), archived=true, "
            "archive_reason=COALESCE(archive_reason,'late-record-of-voided-pair') "
            "WHERE ref=%s RETURNING *",
            (data.stuck, piece["ref"]),
        ).fetchone()
        return {
            "pair": pair, "piece": updated, "archived": True, "completed": False,
            "message": "Late demold record of a voided pair retained for archive only",
        }

    if piece["stuck"] is not None:
        if bool(piece["stuck"]) == data.stuck:
            return {"pair": pair, "piece": piece, "archived": False,
                    "completed": pair["status"] == "complete", "idempotent": True}
        raise DomainError(409, f"Demold judgment for {data.arm.value} of pair {pair_code} is already recorded")

    updated = conn.execute(
        "UPDATE trial_pieces SET stuck=%s, outcome_at=now(), archived=false "
        "WHERE ref=%s RETURNING *",
        (data.stuck, piece["ref"]),
    ).fetchone()
    recorded = conn.execute(
        "SELECT count(*) AS n FROM trial_pieces WHERE pair_code=%s AND stuck IS NOT NULL",
        (pair_code,),
    ).fetchone()["n"]
    completed = False
    if recorded >= 2:
        pair = conn.execute(
            "UPDATE press_pairs SET status='complete', completed_at=now() WHERE code=%s RETURNING *",
            (pair_code,),
        ).fetchone()
        completed = True
    return {"pair": pair, "piece": updated, "archived": False, "completed": completed}
