"""Tests for provenance fields, offline labels, and trip-pack structure."""

import unittest

from src.engine.cascade import (
    ORIGIN_SERVER,
    SAMPLE_DATA_SOURCE,
    build_trip_pack,
    analyze_trip,
)


class TestProvenanceFields(unittest.TestCase):
    def test_demo_result_carries_full_provenance(self) -> None:
        res = analyze_trip("delhi-kanpur-varanasi", delay_minutes=75, transfer_time_min=35)
        self.assertEqual(res["mode"], "demo")
        self.assertEqual(res["origin"], ORIGIN_SERVER)
        self.assertTrue(res["simulated"])
        self.assertEqual(res["data_source"], SAMPLE_DATA_SOURCE)
        self.assertIn("last_updated", res)
        self.assertEqual(res["confidence"], "sample")
        self.assertFalse(res["estimated"])
        self.assertFalse(res["computed_offline"])

    def test_labels_are_from_the_fixed_vocabulary(self) -> None:
        res = analyze_trip("delhi-agra-jaipur", delay_minutes=0, transfer_time_min=35)
        self.assertIn(res["mode"], {"demo", "live"})
        self.assertIn(res["origin"], {"server", "cached", "simulated", "live"})
        # Sample-timetable results must never claim to be live.
        self.assertNotEqual(res["origin"], "live")


class TestTripPack(unittest.TestCase):
    def test_pack_contains_schedules_backups_and_transfer(self) -> None:
        pack = build_trip_pack("delhi-kanpur-varanasi")
        self.assertEqual(pack["schema_version"], "pack-1")
        self.assertEqual(pack["trip_id"], "delhi-kanpur-varanasi")
        self.assertEqual(pack["origin"], "simulated")
        self.assertTrue(pack["simulated"])
        self.assertIn("verified sample timetable", pack["source"])
        self.assertEqual(len(pack["legs"]), 2)
        self.assertEqual(pack["legs"][0]["mode"], "rail")
        self.assertEqual(pack["legs"][1]["mode"], "bus")
        for leg in pack["legs"]:
            self.assertIn("route_name", leg)
            self.assertIn("scheduled_dep", leg)
            self.assertIn("scheduled_arr", leg)
        self.assertGreaterEqual(len(pack["backups"]), 1)
        for backup in pack["backups"]:
            self.assertIn("departure", backup)
            self.assertIn("boarding_point", backup)
        self.assertEqual(pack["transfer_time_min"], 35)
        self.assertIn("generated_at", pack)

    def test_unknown_trip_pack_raises_typed_error(self) -> None:
        from src.engine.cascade import TripNotFoundError

        with self.assertRaises(TripNotFoundError):
            build_trip_pack("mumbai-pune-goa")


if __name__ == "__main__":
    unittest.main()
