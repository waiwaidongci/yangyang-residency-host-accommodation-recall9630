"""Re-review approved placements when a late entrance correction arrives."""
import json

from ..codec import encode, payload_hash
from ..errors import ServiceError
from . import feeds, handoffs, operations, planning


def configure(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS placement_reviews (
            review_id TEXT PRIMARY KEY, digest TEXT NOT NULL, subject TEXT NOT NULL,
            correction_event INTEGER NOT NULL, decided_at INTEGER NOT NULL, outcome TEXT NOT NULL
        )
    """)


def replacement_id(prefix, review_id, handoff):
    digest = payload_hash({"review": review_id, "handoff": handoff})
    return prefix + digest[:40 - len(prefix)]


def approved_at(db, rules, subject, decided_at):
    """Approved step-free placements at the corrected room, in stay order."""
    active = feeds.active(db)
    catalog = {row["id"]: row for row in feeds.rows(db, active["feed"])}
    rows = db.execute("""
        SELECT h.*, p.start_at, p.end_at FROM work_handoffs h
        JOIN business_plans p USING(plan_id)
        WHERE h.state='approved' ORDER BY p.start_at, h.id
    """).fetchall()
    found = []
    for row in rows:
        plan = planning.get(db, row["plan_id"])
        request = json.loads(plan["request"])
        if not request.get("step_free"):
            continue
        option = planning.selected(plan, row["option_id"])
        if subject not in {claim["subject"] for claim in option["claims"]}:
            continue
        states = operations.snapshot(db, decided_at, plan["start_at"])
        room = catalog.get(subject)
        entrance = rules.effective(room, states.get(subject))["access"] if room else None
        if entrance == "verified":
            continue
        found.append((row, plan, request, entrance))
    return found


def relocate(db, rules, review_id, actor, decided_at, row, plan, request):
    start, end = plan["start_at"], plan["end_at"]
    bookings = handoffs.occupied(db, start, end, row["id"])
    _, options, _ = planning.evaluate(db, rules, request, decided_at, start, end, bookings)
    if not options:
        return {"disposition": "blocked", "reason": "no_step_free_alternative"}
    note = f"Placement review {review_id} relocates this stay"
    handoffs.transition(db, {"handoff": row["id"], "expected_sequence": row["sequence"],
                             "action": "cancel", "actor": actor, "at": decided_at, "note": note}, rules)
    plan_id = replacement_id("rp", review_id, row["id"])
    made = planning.make(db, request | {"plan_id": plan_id, "known_at": decided_at,
                                        "start_at": start, "end_at": end}, rules, handoffs.occupied)
    chosen = made["options"][0]
    handoff_id = replacement_id("rh", review_id, row["id"])
    db.execute("INSERT INTO work_handoffs VALUES (?, ?, ?, ?, ?, 'approved', 1)",
               (handoff_id, plan_id, chosen["id"], actor, decided_at))
    db.execute("INSERT INTO work_transitions VALUES (?, 1, 'relocate', ?, ?, ?, 'approved')",
               (handoff_id, actor, decided_at, note))
    db.executemany("INSERT INTO work_claims VALUES (?, ?, ?, ?)",
                   [(handoff_id, claim["subject"], claim["start_at"], claim["end_at"])
                    for claim in chosen["claims"]])
    return {"disposition": "relocated", "reason": "step_free_entrance_unconfirmed",
            "replacement": {"handoff": handoff_id, "plan_id": plan_id, "room": chosen["id"]}}


def review(db, data, rules):
    feeds.fields(data, ("review_id", "actor", "decided_at", "correction"))
    review_id = feeds.token(data["review_id"], "review_id")
    actor = feeds.token(data["actor"], "actor")
    decided_at = feeds.timestamp(data["decided_at"], "decided_at")
    digest = payload_hash(data)
    existing = db.execute("SELECT * FROM placement_reviews WHERE review_id=?", (review_id,)).fetchone()
    if existing:
        if existing["digest"] != digest:
            raise ServiceError(409, "review_conflict",
                               "Review identifier already names a different correction review")
        return json.loads(existing["outcome"])
    fact = operations.submit(db, data["correction"], rules.fact)
    if decided_at < fact["recorded_at"]:
        raise ValueError("Review time cannot predate the correction capture time")
    subject = fact["subject"]
    entries = []
    for row, plan, request, entrance in approved_at(db, rules, subject, decided_at):
        entry = {"handoff": row["id"], "plan_id": plan["plan_id"], "option_id": row["option_id"],
                 "room": subject, "entrance": entrance,
                 "start_at": plan["start_at"], "end_at": plan["end_at"]}
        if plan["start_at"] <= decided_at:
            entries.append(entry | {"disposition": "kept", "reason": "stay_in_progress"})
        else:
            entries.append(entry | relocate(db, rules, review_id, actor, decided_at, row, plan, request))
    outcome = {"review_id": review_id, "subject": subject, "correction_event": fact["event"],
               "decided_at": decided_at, "placements": entries}
    db.execute("INSERT INTO placement_reviews VALUES (?, ?, ?, ?, ?, ?)",
               (review_id, digest, subject, fact["event"], decided_at, encode(outcome)))
    return outcome


def inspect(db, data):
    feeds.fields(data, ("review_id",))
    review_id = feeds.token(data["review_id"], "review_id")
    row = db.execute("SELECT outcome FROM placement_reviews WHERE review_id=?", (review_id,)).fetchone()
    if not row:
        raise ServiceError(404, "review_unknown", "No placement review with this identifier")
    return json.loads(row["outcome"])
