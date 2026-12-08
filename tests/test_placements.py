"""Replay a late entrance correction against approved step-free placements."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service.application import Application
from service.domain import handoffs
from service.domain.workflow import ACTIONS, REPLAY_ACTIONS, configure
from service.errors import ServiceError
from service.scenario import load_steps, play
from tests import FIXTURE_DIRECTORY

A_START, A_END = 1796569200, 1797001200
B_START, B_END = 1797001200, 1798815600
DECIDED = 1796763600


class PlacementReviewTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = Application(Path(directory.name) / "review.sqlite3", configure, ACTIONS, REPLAY_ACTIONS)
        self.steps = json.loads((FIXTURE_DIRECTORY / "backfill-review.json").read_text())
        self.review_data = self.steps[8]["data"]

    def decide(self, **changes):
        data = deepcopy(self.review_data)
        data.update(changes)
        return self.app.dispatch("review-placement-backfill", data)[0]

    def play_setup(self):
        for step in self.steps[:8]:
            self.app.dispatch(step["action"], step["data"])

    def stage(self, rows):
        self.app.dispatch("stage-host-rooms", {"feed": "inline-catalog", "rows": rows})
        self.app.dispatch("publish-host-catchment",
                          {"feed": "inline-catalog", "expected_version": 0, "reason": "发布目录"})

    def book(self, plan_id, handoff, room, known_at, start_at, end_at, step_free=True):
        self.app.dispatch("recall-residency-hosts", {
            "plan_id": plan_id, "known_at": known_at, "start_at": start_at, "end_at": end_at,
            "studios": ["weaving", "letterpress"], "party": 1, "step_free": step_free,
            "maximum_minutes": 30, "arrival_hour": 18, "quiet_required": True})
        self.app.dispatch("open-residency-arrival", {"plan_id": plan_id, "option_id": room,
                                                     "handoff": handoff, "actor": "op-lin", "at": known_at + 5})
        self.app.dispatch("review-residency-arrival", {"handoff": handoff, "expected_sequence": 1,
                                                       "action": "approve", "actor": "op-mira",
                                                       "at": known_at + 6, "note": "复核后批准"})

    def review_input(self, review_id="inline-review", access="stairs"):
        return {"review_id": review_id, "actor": "op-iris", "decided_at": DECIDED,
                "correction": {"fact_id": f"{review_id}-fact", "subject": "riverside-court",
                               "recorded_at": DECIDED, "effective_at": 1796083200,
                               "state": {"open": True, "beds": 1, "access": access},
                               "expected_event": 0}}

    def test_documented_backfill_scenario_plays_through(self):
        results = play(self.app, load_steps(FIXTURE_DIRECTORY / "backfill-review.json"))
        self.assertEqual(results["passed"], len(self.steps))

    def test_kept_and_relocated_form_the_unique_outcome(self):
        self.play_setup()
        outcome = self.decide()
        self.assertEqual(outcome["subject"], "riverside-court")
        self.assertEqual(outcome["correction_event"], 1)
        kept, relocated = outcome["placements"]
        self.assertEqual(kept["handoff"], "artist-one-stay")
        self.assertEqual(kept["disposition"], "kept")
        self.assertEqual(kept["reason"], "stay_in_progress")
        self.assertEqual((kept["room"], kept["start_at"], kept["end_at"]), ("riverside-court", A_START, A_END))
        self.assertEqual(relocated["handoff"], "artist-two-stay")
        self.assertEqual(relocated["disposition"], "relocated")
        self.assertEqual(relocated["replacement"]["room"], "clocktower-house")
        with self.app.storage.connection() as db:
            kept_handoff = handoffs.detail(db, {"handoff": "artist-one-stay"})
            old_handoff = handoffs.detail(db, {"handoff": "artist-two-stay"})
            new_handoff = handoffs.detail(db, {"handoff": relocated["replacement"]["handoff"]})
            first_window = handoffs.occupied(db, A_START, A_END)
            second_window = handoffs.occupied(db, B_START, B_END)
        self.assertEqual([event["action"] for event in kept_handoff["history"]], ["open", "approve"])
        self.assertEqual([event["action"] for event in old_handoff["history"]], ["open", "approve", "cancel"])
        self.assertEqual([event["action"] for event in new_handoff["history"]], ["relocate"])
        self.assertEqual(new_handoff["state"], "approved")
        self.assertEqual(first_window, [{"subject": "riverside-court", "start_at": A_START, "end_at": A_END}])
        self.assertEqual(second_window, [{"subject": "clocktower-house", "start_at": B_START, "end_at": B_END}])
        plan_a = self.app.dispatch("inspect-proposal", {"plan_id": "artist-one-plan"})[0]
        self.assertEqual(plan_a["options"][0]["id"], "riverside-court")
        made = self.app.dispatch("inspect-proposal", {"plan_id": relocated["replacement"]["plan_id"]})[0]
        self.assertEqual([option["id"] for option in made["options"]], ["clocktower-house", "street-end-house"])
        self.assertEqual(made["omissions"]["riverside-court"], "step_free_unconfirmed")

    def test_retry_same_correction_is_replayed_without_new_occupancy(self):
        self.play_setup()
        first = self.decide()
        tables = ("work_claims", "work_handoffs", "work_transitions", "operation_facts", "business_plans")
        with self.app.storage.connection() as db:
            before = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables}
        self.assertEqual(self.decide(), first)
        shown = self.app.dispatch("inspect-placement-review", {"review_id": "riverside-entrance-review"})[0]
        self.assertEqual(shown, first)
        with self.app.storage.connection() as db:
            after = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables}
        self.assertEqual(before, after)

    def test_same_review_identifier_with_different_input_conflicts(self):
        self.play_setup()
        self.decide()
        with self.assertRaises(ServiceError) as failure:
            self.decide(decided_at=DECIDED + 60)
        self.assertEqual(failure.exception.code, "review_conflict")

    def test_second_review_over_same_correction_does_not_relocate_twice(self):
        self.play_setup()
        self.decide()
        again = self.decide(review_id="riverside-entrance-recheck")
        self.assertEqual([entry["disposition"] for entry in again["placements"]], ["kept"])
        with self.app.storage.connection() as db:
            occupied = handoffs.occupied(db, B_START, B_END)
            facts = db.execute("SELECT count(*) FROM operation_facts").fetchone()[0]
        self.assertEqual(occupied, [{"subject": "clocktower-house", "start_at": B_START, "end_at": B_END}])
        self.assertEqual(facts, 1)

    def test_failed_review_commits_nothing_and_can_be_retried(self):
        self.play_setup()
        data = self.review_input()
        data["decided_at"] = DECIDED - 1
        with self.assertRaises(ServiceError) as failure:
            self.app.dispatch("review-placement-backfill", data)
        self.assertEqual(failure.exception.status, 422)
        data["decided_at"] = DECIDED
        outcome = self.app.dispatch("review-placement-backfill", data)[0]
        self.assertEqual(outcome["correction_event"], 1)
        with self.app.storage.connection() as db:
            facts = db.execute("SELECT count(*) FROM operation_facts").fetchone()[0]
        self.assertEqual(facts, 1)

    def test_blocked_relocation_keeps_original_claim(self):
        rows = [row for row in self.steps[0]["data"]["rows"] if row["id"] == "riverside-court"]
        self.stage(rows)
        self.book("late-plan", "late-stay", "riverside-court", 1796637600, B_START, B_END)
        outcome = self.app.dispatch("review-placement-backfill", self.review_input())[0]
        blocked, = outcome["placements"]
        self.assertEqual(blocked["disposition"], "blocked")
        self.assertEqual(blocked["reason"], "no_step_free_alternative")
        with self.app.storage.connection() as db:
            state = handoffs.get(db, "late-stay")["state"]
            occupied = handoffs.occupied(db, B_START, B_END)
        self.assertEqual(state, "approved")
        self.assertEqual(occupied, [{"subject": "riverside-court", "start_at": B_START, "end_at": B_END}])

    def test_non_step_free_placement_is_not_affected(self):
        self.play_setup()
        self.book("ramps-ok-plan", "ramps-ok-stay", "riverside-court", 1796378400, 1796396400, A_START,
                  step_free=False)
        outcome = self.decide()
        self.assertNotIn("ramps-ok-stay", [entry["handoff"] for entry in outcome["placements"]])
        with self.app.storage.connection() as db:
            state = handoffs.get(db, "ramps-ok-stay")["state"]
            occupied = handoffs.occupied(db, 1796396400, A_START)
        self.assertEqual(state, "approved")
        self.assertEqual(occupied, [{"subject": "riverside-court", "start_at": 1796396400, "end_at": A_START}])

    def test_pending_review_handoff_is_rejected_by_normal_recheck(self):
        for step in self.steps[:5]:
            self.app.dispatch(step["action"], step["data"])
        self.app.dispatch("recall-residency-hosts", {
            "plan_id": "pending-plan", "known_at": 1796634000, "start_at": B_START, "end_at": B_END,
            "studios": ["weaving", "letterpress"], "party": 1, "step_free": True,
            "maximum_minutes": 30, "arrival_hour": 18, "quiet_required": True})
        self.app.dispatch("open-residency-arrival", {"plan_id": "pending-plan", "option_id": "riverside-court",
                                                     "handoff": "pending-stay", "actor": "op-lin",
                                                     "at": 1796634300})
        for step in self.steps[5:8]:
            self.app.dispatch(step["action"], step["data"])
        outcome = self.decide()
        self.assertNotIn("pending-stay", [entry["handoff"] for entry in outcome["placements"]])
        with self.assertRaises(ServiceError) as failure:
            self.app.dispatch("review-residency-arrival", {"handoff": "pending-stay", "expected_sequence": 1,
                                                           "action": "approve", "actor": "op-mira",
                                                           "at": DECIDED + 1, "note": "尝试批准"})
        self.assertEqual(failure.exception.code, "no_longer_recommended")

    def test_verified_correction_leaves_no_affected_placements(self):
        self.play_setup()
        outcome = self.app.dispatch("review-placement-backfill", self.review_input(access="verified"))[0]
        self.assertEqual(outcome["placements"], [])
