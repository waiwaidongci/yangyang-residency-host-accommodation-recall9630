"""Bind the online feed, facts, planning and review operations."""
from . import feeds, handoffs, operations, placements, planning
from . import host_recall as rules


def configure(db):
    feeds.configure(db)
    operations.configure(db)
    planning.configure(db)
    handoffs.configure(db)
    placements.configure(db)


def stage(db, data):
    return feeds.stage(db, data, rules.normalize)


def submit(db, data):
    return operations.submit(db, data, rules.fact)


def recommend(db, data):
    return planning.make(db, data, rules, handoffs.occupied)


def recheck(db, data):
    return planning.compare(db, data, rules, handoffs.occupied)


def transition(db, data):
    return handoffs.transition(db, data, rules)


def review_placement(db, data):
    return placements.review(db, data, rules)


ACTIONS = {
    "stage-host-rooms": stage,
    "publish-host-catchment": feeds.publish,
    "record-host-confirmation": submit,
    "recall-residency-hosts": recommend,
    "open-residency-arrival": handoffs.open_review,
    "review-residency-arrival": transition,
    "review-placement-backfill": review_placement,
    "inspect-placement-review": placements.inspect,
    "inspect-proposal": planning.inspect,
    "recheck-proposal": recheck,
    "list-proposals": planning.review_queue,
    "inspect-handoff": handoffs.detail,
    "list-pending-handoffs": handoffs.inbox,
    "inspect-claimed-slots": handoffs.conflicts,
    "feed-publications": feeds.history,
    "fact-history": operations.timeline,
    "facts-at": operations.by_subject,
    "feed-fact-changes": operations.changes,
    "compare-live-facts": operations.reconcile,
    **rules.ACTIONS,
}

REPLAY_ACTIONS = set()
