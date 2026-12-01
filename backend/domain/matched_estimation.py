"""Score every gram band as a same-round one-to-one paired comparison.

The comparison unit is the registered pair: two pieces from the same dough seal
and gram band, one pressed with the baseline insert and one with the candidate
insert. Only pairs whose two judgments are complete count as valid; records of
voided (interrupted-and-redone) pairs are archived and excluded. Each gram band
needs at least eight valid pairs before any posterior comparison is produced.
"""
from core.errors import DomainError
from core.jobs import enqueue
from domain import beta_defects, round_book, study_registry


def pair_arm_counts(conn, code):
    """Aggregate the two judgments of every complete valid pair per band/arm."""
    return {
        (row["band"], row["arm"]): row
        for row in conn.execute(
            "SELECT p.band AS band, tp.arm AS arm, "
            "count(*) AS total, "
            "count(*) FILTER (WHERE tp.stuck) AS stuck "
            "FROM press_pairs p "
            "JOIN trial_pieces tp ON tp.pair_code = p.code "
            "WHERE p.round_code=%s AND p.status='complete' "
            "  AND tp.archived = false AND tp.stuck IS NOT NULL "
            "GROUP BY p.band, tp.arm",
            (code,),
        ).fetchall()
    }


def valid_pair_counts(conn, code):
    return {
        row["band"]: row["pairs"]
        for row in conn.execute(
            "SELECT band, count(*) AS pairs FROM press_pairs "
            "WHERE round_code=%s AND status='complete' GROUP BY band",
            (code,),
        ).fetchall()
    }


def matching(conn, row):
    observed = pair_arm_counts(conn, row["code"])
    pair_totals = valid_pair_counts(conn, row["code"])
    for band in study_registry.bands(conn, row["study"]):
        key = band["code"]
        baseline = observed.get((key, "baseline"))
        candidate = observed.get((key, "candidate"))
        pairs = pair_totals.get(key, 0)
        if pairs < 8 or not baseline or not candidate or min(baseline["total"], candidate["total"]) < 8:
            raise DomainError(
                409,
                f"Mass band {key} needs at least eight valid registered pairs "
                f"(found {pairs}); voided/interrupted pairs and archived late "
                f"records do not count",
            )
        yield key, baseline, candidate, pairs


def prepare(conn, row):
    if row["phase"] != "collecting":
        raise DomainError(409, f"Press round {row['code']} is not in collecting phase (now {row['phase']})")
    list(matching(conn, row))
    conn.execute("UPDATE pressing_rounds SET phase='queued' WHERE code=%s", (row["code"],))
    return enqueue(conn, "compare_press_defects", {"code": row["code"]})


def fit(conn, code):
    row = round_book.fetch(conn, code, lock=True, phase="queued")
    for band, base, test, pairs in matching(conn, row):
        wins, predictive = beta_defects.compare(base, test)
        conn.execute(
            "INSERT INTO band_posteriors(round_code,study,band,wins_probability,baseline_n,candidate_n,"
            "baseline_stuck,candidate_stuck,predicted_clean_run,valid_pairs) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (code, row["study"], band, wins, base["total"], test["total"],
             base["stuck"], test["stuck"], predictive, pairs),
        )
    conn.execute("UPDATE pressing_rounds SET phase='scored' WHERE code=%s", (code,))
    return {"bands": results(conn, code)}


def results(conn, code):
    return conn.execute("SELECT * FROM band_posteriors WHERE round_code=%s ORDER BY band", (code,)).fetchall()
