"""Score every gram band as a same-round one-to-one comparison."""
from core.errors import DomainError
from core.jobs import enqueue
from domain import beta_defects,round_book,study_registry,tray_samples


def matching(conn,row):
    observed={(s["band"],s["arm"]):s for s in tray_samples.counts(conn,row["code"])}
    for band in study_registry.bands(conn,row["study"]):
        key=band["code"]
        baseline=observed.get((key,"baseline"))
        candidate=observed.get((key,"candidate"))
        if not baseline or not candidate or min(baseline["total"],candidate["total"])<8:
            raise DomainError(409,f"Mass band {key} needs at least eight same-dough baseline and candidate pieces")
        yield key,baseline,candidate


def prepare(conn,row):
    list(matching(conn,row))
    conn.execute("UPDATE pressing_rounds SET phase='queued' WHERE code=%s",(row["code"],))
    return enqueue(conn,"compare_press_defects",{"code":row["code"]})


def fit(conn,code):
    row=round_book.fetch(conn,code,lock=True,phase="queued")
    for band,base,test in matching(conn,row):
        wins,predictive=beta_defects.compare(base,test)
        conn.execute(
            "INSERT INTO band_posteriors(round_code,study,band,wins_probability,baseline_n,candidate_n,"
            "baseline_stuck,candidate_stuck,predicted_clean_run) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (code,row["study"],band,wins,base["total"],test["total"],base["stuck"],test["stuck"],predictive),
        )
    conn.execute("UPDATE pressing_rounds SET phase='scored' WHERE code=%s",(code,))
    return {"bands":results(conn,code)}


def results(conn,code):
    return conn.execute("SELECT * FROM band_posteriors WHERE round_code=%s ORDER BY band",(code,)).fetchall()
