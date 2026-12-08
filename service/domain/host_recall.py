"""Recall accessible host rooms via studio catchment and an independently verified entrance index."""
from collections import defaultdict

from . import feeds, operations, planning


REQUIRED = ("studios", "party", "step_free", "maximum_minutes", "arrival_hour", "quiet_required")
OPTIONAL = ("preferred_zone", "limit")
ROOM_FIELDS = ("id", "zone", "beds", "access", "routes", "quiet", "checkin_first", "checkin_last", "reported_at")
ACCESS = ("verified", "unverified", "stairs")
MAX_AGE = 21 * 86400


def access(value):
    if value not in ACCESS:
        raise ValueError("access must be verified, unverified or stairs")
    return value


def normalize(row):
    feeds.fields(row, ROOM_FIELDS)
    routes = row["routes"]
    if not isinstance(routes, dict) or not 1 <= len(routes) <= 8:
        raise ValueError("Supply 1–8 studio walking time records")
    minutes = {feeds.token(studio, "studio").lower(): feeds.number(duration, "minutes", 1, 180)
               for studio, duration in routes.items()}
    if len(minutes) != len(routes):
        raise ValueError("The routing source repeats a normalized studio")
    first = feeds.number(row["checkin_first"], "checkin_first", 0, 23)
    last = feeds.number(row["checkin_last"], "checkin_last", 0, 23)
    if last < first:
        raise ValueError("Split overnight check-in into the next day's listing")
    return {"id": feeds.token(row["id"], "id"), "zone": feeds.token(row["zone"], "zone").lower(),
            "beds": feeds.number(row["beds"], "beds", 1, 8), "access": access(row["access"]), "routes": minutes,
            "quiet": feeds.boolean(row["quiet"], "quiet"), "checkin_first": first, "checkin_last": last,
            "reported_at": feeds.timestamp(row["reported_at"], "reported_at")}


def fact(subject, state):
    feeds.fields(state, ("open", "beds", "access"))
    return {"open": feeds.boolean(state["open"], "open"), "beds": feeds.number(state["beds"], "beds", 0, 8),
            "access": access(state["access"])}


def query(data):
    preferred = data.get("preferred_zone")
    return {"studios": feeds.tags(data["studios"], "studios", 4), "party": feeds.number(data["party"], "party", 1, 8),
            "step_free": feeds.boolean(data["step_free"], "step_free"),
            "maximum_minutes": feeds.number(data["maximum_minutes"], "maximum_minutes", 3, 90),
            "arrival_hour": feeds.number(data["arrival_hour"], "arrival_hour", 0, 23),
            "quiet_required": feeds.boolean(data["quiet_required"], "quiet_required"),
            "preferred_zone": feeds.token(preferred, "preferred_zone").lower() if preferred is not None else None,
            "limit": feeds.number(data.get("limit", 5), "limit", 1, 12)}


def effective(row, state):
    if state is None or state.effective_at < row["reported_at"]:
        return row | {"open": True}
    return row | {"open": state.state["open"], "beds": min(row["beds"], state.state["beds"]),
                  "access": state.state["access"], "reported_at": state.effective_at}


def recall(rows, request):
    studio_index = defaultdict(set)
    verified = set()
    for row in rows:
        for studio, duration in row["routes"].items():
            if duration <= request["maximum_minutes"]:
                studio_index[studio].add(row["id"])
        if row["access"] == "verified":
            verified.add(row["id"])
    by_studio = set.intersection(*(studio_index[studio] for studio in request["studios"]))
    if request["step_free"]:
        chosen = by_studio.intersection(verified)
    else:
        chosen = by_studio
    return chosen, by_studio, verified


def eligibility(row, request, start, by_studio, verified, booked, end):
    if not row["open"] or row["beds"] < request["party"]:
        return "capacity_or_closed"
    if not 0 <= start - row["reported_at"] <= MAX_AGE:
        return "confirmation_expired"
    if row["id"] not in by_studio:
        return "outside_studio_catchment"
    if request["step_free"] and row["id"] not in verified:
        return "step_free_unconfirmed"
    if not row["checkin_first"] <= request["arrival_hour"] <= row["checkin_last"]:
        return "arrival_outside_host_hours"
    if request["quiet_required"] and not row["quiet"]:
        return "quiet_window_unavailable"
    if planning.conflicts([planning.claim(row["id"], start, end)], booked):
        return "host_room_committed"
    return None


def make_option(row, request, states, start, end):
    route_times = {key: row["routes"][key] for key in request["studios"]}
    worst = max(route_times.values())
    leftovers = row["beds"] - request["party"]
    score = 140 - worst * 3 - sum(route_times.values()) // len(route_times) - leftovers * 2
    score += 12 * (row["zone"] == request["preferred_zone"]) + 4 * row["quiet"]
    payload = {"route_minutes": route_times, "longest_walk": worst, "unused_beds": leftovers,
               "zone": row["zone"], "arrival_hour": request["arrival_hour"], "entrance": row["access"]}
    return planning.option(row["id"], score, [planning.claim(row["id"], start, end)], payload,
                           operations.referenced(states, [row["id"]]))


def propose(rows, request, states, start, end, booked):
    current = [effective(row, states.get(row["id"])) for row in rows]
    hits, by_studio, verified = recall(current, request)
    options, omissions = [], {}
    for row in current:
        reason = eligibility(row, request, start, by_studio, verified, booked, end)
        if reason:
            omissions[row["id"]] = reason
        elif row["id"] in hits:
            options.append(make_option(row, request, states, start, end))
    options.sort(key=lambda item: (-item["score"], item["evidence"]["longest_walk"], item["id"]))
    return options[:request["limit"]], omissions


def catchment(db, data):
    feeds.fields(data, ("studio", "maximum_minutes", "start_at"))
    studio = feeds.token(data["studio"], "studio").lower()
    distance = feeds.number(data["maximum_minutes"], "maximum_minutes", 3, 90)
    start = feeds.timestamp(data["start_at"], "start_at")
    active = feeds.active(db)
    by_zone = defaultdict(lambda: {"verified": 0, "unverified": 0, "stairs": 0})
    for row in feeds.rows(db, active["feed"]):
        duration = row["routes"].get(studio)
        if duration is not None and duration <= distance and 0 <= start - row["reported_at"] <= MAX_AGE:
            by_zone[row["zone"]][row["access"]] += 1
    return active | {"studio": studio, "published_catchment_by_zone": dict(by_zone)}


ACTIONS = {"inspect-studio-catchment": catchment}


def entrance_inventory(db, data):
    feeds.fields(data, ("known_at", "start_at"))
    known = feeds.timestamp(data["known_at"], "known_at")
    start = feeds.timestamp(data["start_at"], "start_at")
    active = feeds.active(db)
    states = operations.snapshot(db, known, start)
    changes = []
    for row in feeds.rows(db, active["feed"]):
        live = effective(row, states.get(row["id"]))
        if (row["access"], row["beds"], True) != (live["access"], live["beds"], live["open"]):
            changes.append({"host": row["id"], "published": row["access"], "current": live["access"],
                            "beds": live["beds"], "open": live["open"], "event": states[row["id"]].number})
    return active | {"changed_hosts": changes}


ACTIONS["inspect-entrance-changes"] = entrance_inventory
