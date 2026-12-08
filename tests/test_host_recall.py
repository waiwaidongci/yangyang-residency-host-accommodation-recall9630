"""Tests for joint studio catchment and the verified entrance gate."""
from service.domain import host_recall
from tests.test_domain_workflow import Workbench


class HostTests(Workbench):
    def setUp(self):
        super().setUp()
        self.rows = [host_recall.normalize(row) for row in self.feed["rows"][:-1]]
        self.query = host_recall.query({name: self.plan[name] for name in (*host_recall.REQUIRED, "preferred_zone")})
        self.start_at = self.plan["start_at"]
        self.end_at = self.plan["end_at"]

    def test_catchment_intersects_all_studios_and_accessibility(self):
        eligible, catchment, verified = host_recall.recall(self.rows, self.query)
        self.assertEqual(eligible, {"willow-flat"})
        self.assertEqual(catchment, {"elm-loft", "willow-flat"})
        self.assertIn("train-lodge", verified)

    def test_soft_zone_preference_does_not_override_quiet_requirement(self):
        row = self.rows[0] | {"quiet": False}
        options, excluded = host_recall.propose([row], self.query, {}, self.start_at, self.end_at, [])
        self.assertEqual(options, [])
        self.assertEqual(excluded[row["id"]], "quiet_window_unavailable")

    def test_expired_host_attestation_masks_route_match(self):
        stale = self.rows[0] | {"reported_at": self.start_at - host_recall.MAX_AGE - 1}
        _, omitted = host_recall.propose([stale], self.query, {}, self.start_at, self.end_at, [])
        self.assertEqual(omitted[stale["id"]], "confirmation_expired")

    def test_boundary_hours_admit_arrival_but_not_next_hour(self):
        for hour, expected in ((17, True), (21, True), (22, False)):
            with self.subTest(hour=hour):
                result, _ = host_recall.propose(self.rows, self.query | {"arrival_hour": hour}, {}, self.start_at, self.end_at, [])
                self.assertEqual(bool(result), expected)

    def test_one_second_slot_overlap_disqualifies_room(self):
        booked = [{"subject": "willow-flat", "start_at": self.end_at - 1, "end_at": self.end_at + 200}]
        options, omitted = host_recall.propose(self.rows, self.query, {}, self.start_at, self.end_at, booked)
        self.assertEqual(options, [])
        self.assertEqual(omitted["willow-flat"], "host_room_committed")

    def test_longest_walk_and_spare_capacity_remain_in_the_handoff(self):
        self.start()
        result = self.run_step(3)["options"][0]
        self.assertEqual(result["evidence"]["longest_walk"], 13)
        self.assertEqual(result["evidence"]["unused_beds"], 0)
