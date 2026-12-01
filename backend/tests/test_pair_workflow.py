"""Pair-first workflow rules from the 留糕 paired retest brief.

Covers:
* pair registration validation (same round dough, enrolled band, one arm each);
* eight valid complete pairs per gram band gate and Bayesian scoring;
* interrupted-pair redo voiding the original and archiving late records;
* concurrent redo applications issuing exactly one replacement pair;
* contamination voiding a round while keeping historical results;
* the 0.80 posterior release gate and signed card;
* the legacy tray endpoint routing registered refs into pair lifecycle.
"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.db import transaction
from core.errors import DomainError
from core.queue_worker import perform_one
from domain import matched_estimation, pair_book, release_witnesses, round_book, study_registry, tray_samples
from domain.pair_book import Arm, PairOutcomeInput, PairPieceInput, PairRegisterInput, RedoInput
from domain.release_witnesses import ReleaseInput, WitnessInput
from domain.round_book import BreakInput, RoundInput
from domain.study_registry import BandInput, StudyInput

BAND = "G36-40"


def suffix():
    return uuid.uuid4().hex[:12].upper()


def make_study(conn, bands=((BAND, 36, 40),)):
    code = f"ST-{suffix()}"
    study_registry.add(conn, StudyInput(
        code=code, alternative="PRESS-B", baseline="PRESS-A", release_seconds=18,
        mass_bands=[BandInput(code=b, min_g=lo, max_g=hi) for b, lo, hi in bands],
    ))
    return code


def open_round(conn, study, dough="DOUGH-18"):
    code = f"R-{suffix()}"
    return round_book.open_round(conn, RoundInput(code=code, study=study, dough=dough))


def piece_ref(row_code, tag):
    return f"{row_code}-{tag}"[:36]


def register_pair(conn, row, index, *, band=BAND, masses=(38, 39), redo_of=None,
                  pair_code=None, refs=None, dough=None):
    if refs is None:
        refs = [
            PairPieceInput(ref=piece_ref(row["code"], f"P{index}A"), mass_g=masses[0], arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], f"P{index}B"), mass_g=masses[1], arm=Arm.candidate),
        ]
    data = PairRegisterInput(code=pair_code, band=band, dough=dough, redo_of=redo_of, pieces=refs)
    return pair_book.register(conn, row, data, "operator")


def judge(conn, row, pair_code, arm, stuck):
    return pair_book.record_outcome(conn, row, pair_code,
                                   PairOutcomeInput(arm=Arm(arm), stuck=stuck))


def complete_pair(conn, row, pair_code, base_stuck, cand_stuck):
    judge(conn, row, pair_code, "baseline", base_stuck)
    return judge(conn, row, pair_code, "candidate", cand_stuck)


def fill_eight_pairs(conn, row, base_stuck_pattern, cand_stuck_pattern=None, start=1):
    """Register and complete eight pairs; patterns are bool sequences."""
    codes = []
    if cand_stuck_pattern is None:
        cand_stuck_pattern = [False] * 8
    for i in range(8):
        idx = start + i
        created = register_pair(conn, row, idx)
        code = created["pair"]["code"]
        complete_pair(conn, row, code, base_stuck_pattern[i], cand_stuck_pattern[i])
        codes.append(code)
    return codes


def run_compare_and_wait(code):
    with transaction() as conn:
        row = round_book.fetch(conn, code, lock=True, phase="collecting")
        job = matched_estimation.prepare(conn, row)
        job_id = job["id"]
    assert perform_one() is True
    with transaction() as conn:
        job_row = conn.execute("SELECT status, error FROM jobs WHERE id=%s", (job_id,)).fetchone()
        assert job_row["status"] == "succeeded", job_row["error"]
        row = round_book.fetch(conn, code)
        assert row["phase"] == "scored"
        return matched_estimation.results(conn, code)


def expect_domain(status, fn, *args, **kwargs):
    with pytest.raises(DomainError) as exc:
        with transaction() as conn:
            fn(conn, *args, **kwargs)
    assert exc.value.status == status, exc.value.detail
    return exc.value.detail


# --------------------------------------------------------------------------- #
# Registration validation
# --------------------------------------------------------------------------- #

def test_pair_registration_requires_matching_round_dough_band_and_arms(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        good = register_pair(conn, row, 1)
        assert good["created"] is True
        assert good["pair"]["status"] == "open"
        assert {p["arm"] for p in good["pieces"]} == {"baseline", "candidate"}
        assert all(p["stuck"] is None for p in good["pieces"])

        # Two baseline pieces is not a pair.
        bad_arms = PairRegisterInput(band=BAND, pieces=[
            PairPieceInput(ref=piece_ref(row["code"], "X1"), mass_g=38, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "X2"), mass_g=39, arm=Arm.baseline),
        ])
        with pytest.raises(DomainError) as ei:
            pair_book.register(conn, row, bad_arms, "operator")
        assert ei.value.status == 409

        # Mass outside the enrolled gram band.
        bad_mass = PairRegisterInput(band=BAND, pieces=[
            PairPieceInput(ref=piece_ref(row["code"], "M1"), mass_g=41, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "M2"), mass_g=39, arm=Arm.candidate),
        ])
        with pytest.raises(DomainError) as ei:
            pair_book.register(conn, row, bad_mass, "operator")
        assert "outside band" in ei.value.detail

        # A different dough seal (the next batch) must not join this round.
        bad_dough = PairRegisterInput(band=BAND, dough="DOUGH-19", pieces=[
            PairPieceInput(ref=piece_ref(row["code"], "D1"), mass_g=38, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "D2"), mass_g=39, arm=Arm.candidate),
        ])
        with pytest.raises(DomainError) as ei:
            pair_book.register(conn, row, bad_dough, "operator")
        assert "dough seal" in ei.value.detail

        # Reusing a sample ref is rejected.
        dup = PairRegisterInput(band=BAND, pieces=[
            PairPieceInput(ref=good["pieces"][0]["ref"], mass_g=38, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "DUP2"), mass_g=39, arm=Arm.candidate),
        ])
        with pytest.raises(DomainError) as ei:
            pair_book.register(conn, row, dup, "operator")
        assert ei.value.status == 409

        # Unknown band.
        unknown_band = PairRegisterInput(band="G99-99", pieces=[
            PairPieceInput(ref=piece_ref(row["code"], "U1"), mass_g=99, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "U2"), mass_g=99, arm=Arm.candidate),
        ])
        with pytest.raises(DomainError) as ei:
            pair_book.register(conn, row, unknown_band, "operator")
        assert ei.value.status == 409


# --------------------------------------------------------------------------- #
# Eight valid pairs gate + Bayesian result
# --------------------------------------------------------------------------- #

def test_compare_needs_eight_valid_pairs_and_scores_from_pair_judgments(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        fill_eight_pairs(conn, row,
                         base_stuck_pattern=[True] * 6 + [False] * 2,
                         cand_stuck_pattern=[True] + [False] * 7)
        code = row["code"]
        # Seven pairs would have been rejected; here exactly eight are complete.
        summary = pair_book.summary(conn, code)
        assert summary[0]["complete_pairs"] == 8

    bands = run_compare_and_wait(code)
    assert len(bands) == 1
    band = bands[0]
    assert band["valid_pairs"] == 8
    assert band["baseline_n"] == 8 and band["candidate_n"] == 8
    assert band["baseline_stuck"] == 6 and band["candidate_stuck"] == 1
    # P(p_baseline - p_candidate > 0.10) with Beta(1,1) updates.
    assert band["wins_probability"] > 0.80
    assert 0 < band["predicted_clean_run"] < 1


def test_compare_rejected_below_eight_valid_pairs(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        for i in range(7):
            created = register_pair(conn, row, i + 1)
            complete_pair(conn, row, created["pair"]["code"], False, False)
        with pytest.raises(DomainError) as ei:
            matched_estimation.prepare(conn, row)
        assert ei.value.status == 409
        assert "eight valid registered pairs" in ei.value.detail
        # Round stays collecting so the crew can add the missing pair.
        fresh = round_book.fetch(conn, row["code"])
        assert fresh["phase"] == "collecting"


def test_both_gram_bands_must_have_eight_pairs(pg):
    with transaction() as conn:
        study = make_study(conn, bands=(("G36-40", 36, 40), ("G41-45", 41, 45)))
        row = open_round(conn, study)
        # Eight complete pairs only in G36-40; G41-45 has none.
        for i in range(8):
            created = register_pair(conn, row, i + 1, band="G36-40")
            complete_pair(conn, row, created["pair"]["code"], False, False)
        with pytest.raises(DomainError) as ei:
            matched_estimation.prepare(conn, row)
        assert "G41-45" in ei.value.detail and "eight valid" in ei.value.detail


# --------------------------------------------------------------------------- #
# Interruption, redo, archive
# --------------------------------------------------------------------------- #

def test_interrupted_pair_redo_voids_original_and_archives_late_records(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        old = register_pair(conn, row, 10)
        old_code = old["pair"]["code"]
        # Only the baseline piece was pressed before the interruption.
        judge(conn, row, old_code, "baseline", True)

        new_refs = [
            PairPieceInput(ref=piece_ref(row["code"], "R1A"), mass_g=37, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "R1B"), mass_g=40, arm=Arm.candidate),
        ]
        redo = pair_book.grant_redo(
            conn, row, old_code, "operator",
            note="one piece pressed, interrupted",
            pieces=RedoInput(pieces=new_refs).pieces,
        )
        assert redo["created"] is True
        new_code = redo["pair"]["code"]
        assert new_code != old_code
        assert redo["pair"]["redo_of"] == old_code

        old_pair = pair_book.fetch_pair(conn, old_code)
        assert old_pair["status"] == "void"
        old_pieces = pair_book.pieces_view(conn, old_code)
        assert all(p["archived"] for p in old_pieces)

        # A late demold slip for the old candidate still lands, archive-only.
        late = judge(conn, row, old_code, "candidate", True)
        assert late["archived"] is True and late["completed"] is False
        assert late["piece"]["stuck"] is True

        # The replacement pair is pressed to completion (both clean).
        complete_pair(conn, row, new_code, False, False)

        # Seven further clean pairs bring the band to eight valid pairs.
        for i in range(7):
            created = register_pair(conn, row, 20 + i)
            complete_pair(conn, row, created["pair"]["code"], False, False)
        code = row["code"]

    bands = run_compare_and_wait(code)
    band = bands[0]
    assert band["valid_pairs"] == 8
    # The voided original's stuck baseline and the archived late candidate must
    # not enter the arm counts; every counted judgment here is clean.
    assert band["baseline_stuck"] == 0
    assert band["candidate_stuck"] == 0
    assert band["baseline_n"] == 8 and band["candidate_n"] == 8

    with transaction() as conn:
        apps = conn.execute(
            "SELECT count(*) AS n FROM pair_redo_applications WHERE pair_code=%s", (old_code,),
        ).fetchone()["n"]
        replacements = conn.execute(
            "SELECT count(*) AS n FROM press_pairs WHERE redo_of=%s", (old_code,),
        ).fetchone()["n"]
        assert apps == 1 and replacements == 1


def test_redo_without_pieces_can_attach_later(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        old = register_pair(conn, row, 30)
        old_code = old["pair"]["code"]
        judge(conn, row, old_code, "baseline", False)

        redo = pair_book.grant_redo(conn, row, old_code, "operator", note="resume")
        new_code = redo["pair"]["code"]
        assert redo["created"] is True and redo["pieces"] == []

        attached = pair_book.attach(conn, row, new_code, pair_book.PairPiecesInput(pieces=[
            PairPieceInput(ref=piece_ref(row["code"], "AT1A"), mass_g=36, arm=Arm.baseline),
            PairPieceInput(ref=piece_ref(row["code"], "AT1B"), mass_g=40, arm=Arm.candidate),
        ]), "operator")
        assert len(attached["pieces"]) == 2
        complete_pair(conn, row, new_code, False, True)
        assert pair_book.fetch_pair(conn, new_code)["status"] == "complete"


def test_completed_pair_cannot_be_redone(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        pair = register_pair(conn, row, 40)
        complete_pair(conn, row, pair["pair"]["code"], True, False)
        with pytest.raises(DomainError) as ei:
            pair_book.grant_redo(conn, row, pair["pair"]["code"], "operator")
        assert ei.value.status == 409


def test_concurrent_redo_applications_issue_one_replacement(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        old = register_pair(conn, row, 50)
        old_code = old["pair"]["code"]
        judge(conn, row, old_code, "baseline", True)
        row_code = row["code"]
        study_code = row["study"]
        dough = row["dough"]

    row_like = {"code": row_code, "study": study_code, "dough": dough}
    outcomes = []
    errors = []
    barrier = threading.Barrier(2)

    def submit():
        barrier.wait()
        try:
            with transaction() as conn:
                result = pair_book.grant_redo(conn, row_like, old_code, "operator",
                                              note="simultaneous application")
                outcomes.append((result["created"], result["pair"]["code"]))
        except Exception as exc:  # noqa: BLE001 - recorded for assertion
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit), pool.submit(submit)]
        for f in futures:
            f.result(timeout=30)

    assert errors == [], errors
    assert len(outcomes) == 2
    codes = {code for _created, code in outcomes}
    assert len(codes) == 1, outcomes
    created_flags = sorted(created for created, _ in outcomes)
    assert created_flags == [False, True]  # one grant, one idempotent replay

    with transaction() as conn:
        replacements = conn.execute(
            "SELECT code, status FROM press_pairs WHERE redo_of=%s", (old_code,),
        ).fetchall()
        assert len(replacements) == 1
        assert replacements[0]["status"] == "open"
        apps = conn.execute(
            "SELECT requested_by, replacement_code FROM pair_redo_applications "
            "WHERE pair_code=%s ORDER BY id", (old_code,),
        ).fetchall()
        assert len(apps) == 2  # both applications are on file
        expected_code = codes.pop()
        assert all(a["replacement_code"] == expected_code for a in apps)
        assert pair_book.fetch_pair(conn, old_code)["status"] == "void"


# --------------------------------------------------------------------------- #
# Contamination, release gate, signed card
# --------------------------------------------------------------------------- #

def _scored_strong_round(pg, *, base_pattern=None, cand_pattern=None):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        if base_pattern is None:
            base_pattern = [True] * 6 + [False] * 2
        if cand_pattern is None:
            cand_pattern = [True] + [False] * 7
        fill_eight_pairs(conn, row, base_pattern, cand_pattern)
        code = row["code"]
    bands = run_compare_and_wait(code)
    return code, bands[0]


def test_contamination_voids_round_but_history_remains_and_release_blocked(pg):
    code, band = _scored_strong_round(pg)
    assert band["wins_probability"] >= 0.80

    with transaction() as conn:
        row = round_book.fetch(conn, code, lock=True)
        round_book.void(conn, row, BreakInput(
            mixed_with="DOUGH-19", witness_note="noon refill with a new dough lot"), "operator")

    with transaction() as conn:
        assert round_book.fetch(conn, code)["phase"] == "void"
        # Historical posterior stays readable.
        history = matched_estimation.results(conn, code)
        assert len(history) == 1 and history[0]["wins_probability"] == band["wins_probability"]
        # Witness/release require the scored phase.
        with pytest.raises(DomainError) as ei:
            round_book.fetch(conn, code, phase="scored")
        assert ei.value.status == 409
        with pytest.raises(DomainError) as ei:
            matched_estimation.prepare(conn, round_book.fetch(conn, code, lock=True))
        assert ei.value.status == 409


def test_release_requires_probability_gate_witness_and_admin_card(pg):
    # Strong improvement -> witness + admin release succeeds.
    code, band = _scored_strong_round(pg)
    photo = f"FACE-{suffix()}"
    card = f"CARD-{suffix()}"
    with transaction() as conn:
        row = round_book.fetch(conn, code, lock=True, phase="scored")
        witness = release_witnesses.record(conn, row, WitnessInput(
            dough="DOUGH-18", mold="PRESS-B", photo_ref=photo,
            actual_seconds=18, clean_face=True), "operator")
        assert witness["photo_ref"] == photo
        released = release_witnesses.release(conn, row, ReleaseInput(card_ref=card), "admin")
        assert released["card_ref"] == card
        assert round_book.fetch(conn, code)["phase"] == "released"

    # Weak improvement below .80 -> release refused even with a valid witness.
    weak_code, weak_band = _scored_strong_round(
        pg,
        base_pattern=[True] * 4 + [False] * 4,
        cand_pattern=[True] * 2 + [False] * 6,
    )
    assert weak_band["wins_probability"] < 0.80
    with transaction() as conn:
        row = round_book.fetch(conn, weak_code, lock=True, phase="scored")
        release_witnesses.record(conn, row, WitnessInput(
            dough="DOUGH-18", mold="PRESS-B", photo_ref=f"FACE-{suffix()}",
            actual_seconds=19, clean_face=True), "operator")
        with pytest.raises(DomainError) as ei:
            release_witnesses.release(conn, row, ReleaseInput(card_ref=f"CARD-{suffix()}"), "admin")
        assert ei.value.status == 409 and "not established" in ei.value.detail

    # Timing outside the +-2s window is refused at sign-off even with a witness.
    timing_code, _ = _scored_strong_round(pg)
    with transaction() as conn:
        row = round_book.fetch(conn, timing_code, lock=True, phase="scored")
        release_witnesses.record(conn, row, WitnessInput(
            dough="DOUGH-18", mold="PRESS-B", photo_ref=f"FACE-{suffix()}",
            actual_seconds=30, clean_face=True), "operator")
        with pytest.raises(DomainError) as ei:
            release_witnesses.release(conn, row, ReleaseInput(card_ref=f"CARD-{suffix()}"), "admin")
        assert ei.value.status == 409 and "timing" in ei.value.detail

    # A non-clean insert face is refused as well.
    dirty_code, _ = _scored_strong_round(pg)
    with transaction() as conn:
        row = round_book.fetch(conn, dirty_code, lock=True, phase="scored")
        release_witnesses.record(conn, row, WitnessInput(
            dough="DOUGH-18", mold="PRESS-B", photo_ref=f"FACE-{suffix()}",
            actual_seconds=18, clean_face=False), "operator")
        with pytest.raises(DomainError) as ei:
            release_witnesses.release(conn, row, ReleaseInput(card_ref=f"CARD-{suffix()}"), "admin")
        assert ei.value.status == 409 and "clean insert" in ei.value.detail


# --------------------------------------------------------------------------- #
# Legacy tray endpoint bridges to registered pairs
# --------------------------------------------------------------------------- #

def test_tray_endpoint_routes_registered_refs_into_pair_lifecycle(pg):
    with transaction() as conn:
        study = make_study(conn)
        row = open_round(conn, study)
        created = register_pair(conn, row, 60, masses=(37, 38))
        pair_code = created["pair"]["code"]
        base_ref = created["pieces"][0]["ref"]
        cand_ref = created["pieces"][1]["ref"]

        tray = tray_samples.Tray(
            dough="DOUGH-18", mold="PRESS-A", band=BAND, arm=tray_samples.Arm.baseline,
            pieces=[tray_samples.Piece(ref=base_ref, mass_g=37, stuck=True)],
        )
        out = tray_samples.record(conn, row, tray)
        assert out["routed_to_pairs"] == 1

        tray2 = tray_samples.Tray(
            dough="DOUGH-18", mold="PRESS-B", band=BAND, arm=tray_samples.Arm.candidate,
            pieces=[tray_samples.Piece(ref=cand_ref, mass_g=38, stuck=False)],
        )
        out2 = tray_samples.record(conn, row, tray2)
        assert out2["routed_to_pairs"] == 1
        assert pair_book.fetch_pair(conn, pair_code)["status"] == "complete"
