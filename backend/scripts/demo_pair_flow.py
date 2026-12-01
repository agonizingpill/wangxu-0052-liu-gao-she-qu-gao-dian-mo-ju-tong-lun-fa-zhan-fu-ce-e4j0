"""End-to-end walkthrough of the pair-first 留糕 retest brief over HTTP.

Prerequisites: the API is running (default http://127.0.0.1:19631) and the
queue worker is consuming ``compare_press_defects`` jobs; ``scripts.seed_demo``
has installed users and the STUDY-Q2 / DOUGH-18 catalog.

The script reproduces the whole shift:

1. operator opens a DOUGH-18 round on STUDY-Q2 (PRESS-A baseline, PRESS-B test);
2. eight valid registered pairs per gram band with crafted stick judgments;
3. one interrupted pair (only one arm pressed) -> two operators submit the redo
   application concurrently -> exactly one replacement pair is issued;
4. the original pair's late demold slip is accepted but archived;
5. compare via the worker -> posterior P(drop > 10pp) for each band >= .80;
6. operator witnesses FACE-18 at 18 s on a clean PRESS-B; admin signs the card;
7. a DOUGH-19 refill contaminates a second round and blocks comparison;
8. a round without eight pairs is rejected by the comparison gate;
9. the viewer role can read results but cannot register pairs.

Run:
    DATABASE_URL=... python -m scripts.demo_pair_flow
(API_BASE may override the base URL.)
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

BASE = os.environ.get("API_BASE", "http://127.0.0.1:19631").rstrip("/")
ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "admin-wangxu-demo")
OPERATOR_PASSWORD = os.environ.get("DEMO_OPERATOR_PASSWORD", "operator-wangxu-demo")
VIEWER_PASSWORD = os.environ.get("DEMO_VIEWER_PASSWORD", "viewer-wangxu-demo")

FAILURE = []


def call(method, path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"detail": raw}


def login(username, password):
    status, body = call("POST", "/auth/login", body={"username": username, "password": password})
    if status != 200:
        raise SystemExit(f"login {username} failed: {status} {body}")
    return body["access_token"]


def check(label, condition, detail=""):
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {label}" + (f" -- {detail}" if detail else ""))
    if not condition:
        FAILURE.append(label)


def register_pair(op, round_code, band, tag, masses, arms_refs=None):
    if arms_refs is None:
        arms_refs = [
            {"ref": f"{round_code}-{tag}-A", "mass_g": masses[0], "arm": "baseline"},
            {"ref": f"{round_code}-{tag}-B", "mass_g": masses[1], "arm": "candidate"},
        ]
    status, body = call("POST", f"/rounds/{round_code}/pairs", op,
                        {"band": band, "pieces": arms_refs})
    if status != 201:
        raise RuntimeError(f"register pair {tag} failed: {status} {body}")
    return body["pair"]["code"]


def judge(op, round_code, pair_code, arm, stuck):
    status, body = call("POST", f"/rounds/{round_code}/pairs/{pair_code}/outcomes", op,
                       {"arm": arm, "stuck": stuck})
    if status != 201:
        raise RuntimeError(f"outcome {pair_code}/{arm} failed: {status} {body}")
    return body


def complete(op, round_code, pair_code, base_stuck, cand_stuck):
    judge(op, round_code, pair_code, "baseline", base_stuck)
    return judge(op, round_code, pair_code, "candidate", cand_stuck)


def wait_job(token, job_id, tries=60):
    for _ in range(tries):
        status, body = call("GET", f"/jobs/{job_id}", token)
        if status == 200 and body.get("status") in {"succeeded", "failed"}:
            return body
        time.sleep(0.25)
    raise RuntimeError(f"job {job_id} did not finish")


def main():
    admin = login("admin", ADMIN_PASSWORD)
    op = login("operator", OPERATOR_PASSWORD)
    viewer = login("viewer", VIEWER_PASSWORD)
    suffix = uuid.uuid4().hex[:8].upper()
    round_code = f"ROUND-{suffix}"
    print(f"== scenario round {round_code} on STUDY-Q2 / DOUGH-18 ==")

    status, body = call("POST", "/rounds", op,
                        {"code": round_code, "study": "STUDY-Q2", "dough": "DOUGH-18"})
    check("open DOUGH-18 round", status == 201, str(body.get("code")))

    # --- G36-40: eight core pairs; baseline 6/8 stuck, candidate 1/8 -------
    g36 = []
    for i in range(1, 9):
        code = register_pair(op, round_code, "G36-40", f"36-{i:02d}",
                            (36 + (i % 5), 38 + (i % 3)))
        g36.append(code)
        complete(op, round_code, code, base_stuck=i <= 6, cand_stuck=i == 1)

    # --- G41-45: eight core pairs; baseline 5/8 stuck, candidate 1/8 -------
    g41 = []
    for i in range(1, 9):
        code = register_pair(op, round_code, "G41-45", f"41-{i:02d}",
                            (41 + (i % 5), 43 + (i % 3)))
        g41.append(code)
        complete(op, round_code, code, base_stuck=i <= 5, cand_stuck=i == 1)

    # --- Interrupted pair in G36-40: only the baseline piece was pressed ----
    bad = register_pair(op, round_code, "G36-40", "BAD", (38, 39))
    judge(op, round_code, bad, "baseline", True)
    check("interrupted pair stays open after one judgment",
          call("GET", f"/rounds/{round_code}/pairs/{bad}", op)[1]["pair"]["status"] == "open")

    # Two operators file the redo application at the same instant, each with
    # the two new weighed pieces. Only one replacement pair may be issued.
    redo_payload = {
        "note": "pair interrupted after one press; redo with two new pieces",
        "pieces": [
            {"ref": f"{round_code}-RED-A", "mass_g": 37, "arm": "baseline"},
            {"ref": f"{round_code}-RED-B", "mass_g": 40, "arm": "candidate"},
        ],
    }

    def submit_redo(_idx):
        return call("POST", f"/rounds/{round_code}/pairs/{bad}/redo", op, redo_payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        redo_results = list(pool.map(submit_redo, (0, 1)))
    codes = {b["pair"]["code"] for s, b in redo_results if s == 201}
    created_flags = sorted(b.get("created") for s, b in redo_results)
    check("both concurrent redo applications accepted",
          all(s == 201 for s, _ in redo_results), str([s for s, _ in redo_results]))
    check("concurrent redo issues exactly one new pair", len(codes) == 1, str(codes))
    check("one grant and one idempotent replay", created_flags == [False, True], str(created_flags))
    replacement = next(iter(codes))

    status, old_detail = call("GET", f"/rounds/{round_code}/pairs/{bad}", op)
    check("original pair voided", old_detail["pair"]["status"] == "void")
    check("both redo applications recorded", len(old_detail["redo_applications"]) == 2,
          str(len(old_detail["redo_applications"])))

    # A late demold slip for the voided original is accepted but archived.
    late = judge(op, round_code, bad, "candidate", True)
    check("late record of voided pair archived only", late.get("archived") is True,
          late.get("message", ""))

    # The replacement pair is pressed with both inserts, both clean.
    done = complete(op, round_code, replacement, False, False)
    check("replacement pair completes", done["completed"] is True)

    status, listing = call("GET", f"/rounds/{round_code}/pairs", op)
    pair_rows = listing["pairs"]
    complete_count = sum(1 for item in pair_rows if item["pair"]["status"] == "complete")
    void_count = sum(1 for item in pair_rows if item["pair"]["status"] == "void")
    check("17 complete pairs (8+1 G36 and 8 G41) and 1 void pair",
          complete_count == 17 and void_count == 1, f"complete={complete_count} void={void_count}")

    # --- Compare through the worker -----------------------------------------
    status, job = call("POST", f"/rounds/{round_code}/compare", op)
    check("compare enqueued", status == 202, str(job))
    finished = wait_job(admin, job["id"])
    check("compare job succeeded", finished["status"] == "succeeded", finished.get("error") or "")

    status, result = call("GET", f"/rounds/{round_code}/compare", op)
    bands = {b["band"]: b for b in result["bands"]}
    print("band results:")
    for band_code, band in sorted(bands.items()):
        print(f"  {band_code}: valid_pairs={band['valid_pairs']} "
              f"baseline {band['baseline_stuck']}/{band['baseline_n']} "
              f"candidate {band['candidate_stuck']}/{band['candidate_n']} "
              f"P(drop>10pp)={band['wins_probability']:.4f} "
              f"P(next 12 clean)={band['predicted_clean_run']:.4f}")
    check("both bands scored with >=8 valid pairs",
          all(b["valid_pairs"] >= 8 for b in bands.values()), str(list(bands)))
    check("both bands clear the .80 confidence gate",
          all(b["wins_probability"] >= 0.80 for b in bands.values()),
          ", ".join(f"{k}={v['wins_probability']:.3f}" for k, v in bands.items()))
    check("G36 counts exclude archived voided pair (6 stuck / 9)",
          bands["G36-40"]["baseline_stuck"] == 6 and bands["G36-40"]["candidate_stuck"] == 1
          and bands["G36-40"]["baseline_n"] == 9)

    # --- Witness + signed release card --------------------------------------
    photo = f"FACE-18-{suffix}"
    status, witness = call("POST", f"/rounds/{round_code}/witness", op,
                           {"dough": "DOUGH-18", "mold": "PRESS-B",
                            "photo_ref": photo, "actual_seconds": 18, "clean_face": True})
    check("FACE-18 witness recorded at 18s clean", status == 201, str(witness.get("detail")))

    card_ref = f"CARD-Q2-{suffix}"
    status, card = call("POST", f"/rounds/{round_code}/release", admin, {"card_ref": card_ref})
    check("admin signs insert release card", status == 201, str(card.get("detail")))
    status, fetched = call("GET", f"/rounds/{round_code}/release", admin)
    check("release card retrievable", status == 200 and fetched["card_ref"] == card_ref)

    # --- Role boundaries ----------------------------------------------------
    status, _ = call("POST", f"/rounds/{round_code}/pairs", viewer,
                      {"band": "G36-40", "pieces": [
                          {"ref": f"{round_code}-V-A", "mass_g": 38, "arm": "baseline"},
                          {"ref": f"{round_code}-V-B", "mass_g": 39, "arm": "candidate"}]})
    check("viewer cannot register pairs (403)", status == 403, str(status))
    status, _ = call("POST", f"/rounds/{round_code}/release", op, {"card_ref": f"CARD-X-{suffix}"})
    check("operator cannot sign release (403)", status == 403, str(status))
    status, _ = call("GET", f"/rounds/{round_code}/compare", viewer)
    check("viewer can read comparison results", status == 200, str(status))

    # --- DOUGH-19 refill contaminates a second round -----------------------
    mix_code = f"ROUND-MIX-{suffix}"[:36]
    call("POST", "/rounds", op, {"code": mix_code, "study": "STUDY-Q2", "dough": "DOUGH-18"})
    register_pair(op, mix_code, "G36-40", "MIX", (38, 39))
    status, broken = call("POST", f"/rounds/{mix_code}/contamination", op,
                          {"mixed_with": "DOUGH-19",
                           "witness_note": "busy shift added a DOUGH-19 noon lot; round invalid"})
    check("DOUGH-19 mix registered as contamination", status == 201, str(broken.get("detail")))
    status, detail = call("GET", f"/rounds/{mix_code}", op)
    check("contaminated round phase void", detail["round"]["phase"] == "void")
    status, blocked = call("POST", f"/rounds/{mix_code}/compare", op)
    check("voided round cannot be compared", status == 409, str(blocked.get("detail")))

    # --- Underfilled round is rejected by the eight-pair gate --------------
    short_code = f"ROUND-SHORT-{suffix}"[:36]
    call("POST", "/rounds", op, {"code": short_code, "study": "STUDY-Q2", "dough": "DOUGH-18"})
    status, blocked = call("POST", f"/rounds/{short_code}/compare", op)
    check("round without eight valid pairs rejected", status == 409
          and "eight valid registered pairs" in blocked.get("detail", ""), blocked.get("detail", ""))

    print()
    if FAILURE:
        print(f"DEMO FAILED: {len(FAILURE)} check(s): {FAILURE}")
        sys.exit(1)
    print("DEMO OK: pair registration, concurrent redo dedupe, archive-only late records,")
    print("          eight-pair gate, >10pp confidence, witness and signed release all verified.")


if __name__ == "__main__":
    main()
