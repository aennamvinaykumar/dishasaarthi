import unittest

from src.engine.cascade import (
    InvalidParameterError,
    TripNotFoundError,
    analyze_trip,
    classify_buffer,
    parse_int_param,
    verify_explanation,
)


class TestCascadeEngine(unittest.TestCase):
    def test_green_connection_low_fog(self) -> None:
        res = analyze_trip("delhi-kanpur-varanasi", delay_minutes=0, transfer_time_min=35)
        self.assertEqual(res["status"], "green")
        self.assertEqual(res["buffer_minutes"], 55)
        self.assertIsNone(res["recommended_backup"])
        self.assertEqual(len(res["explanation_lines"]), 3)
        self.assertTrue(res["guardrail_verified"])

    def test_amber_tight_connection(self) -> None:
        res = analyze_trip("delhi-kanpur-varanasi", delay_minutes=30, transfer_time_min=35)
        self.assertEqual(res["status"], "amber")
        self.assertEqual(res["buffer_minutes"], 25)
        self.assertIsNotNone(res["recommended_backup"])
        self.assertEqual(res["recommended_backup"]["title"], "Take the 11:15 AM Express Bus")
        self.assertTrue(res["guardrail_verified"])

    def test_red_missed_connection(self) -> None:
        res = analyze_trip("delhi-kanpur-varanasi", delay_minutes=75, transfer_time_min=35)
        self.assertEqual(res["status"], "red")
        self.assertEqual(res["buffer_minutes"], -20)
        self.assertIsNotNone(res["recommended_backup"])
        self.assertEqual(res["recommended_backup"]["title"], "Take the 11:15 AM Express Bus")
        self.assertIn("miss", res["explanation_text"].lower())
        self.assertTrue(res["guardrail_verified"])

    def test_buffer_boundaries(self) -> None:
        self.assertEqual(classify_buffer(45), "green")
        self.assertEqual(classify_buffer(44), "amber")
        self.assertEqual(classify_buffer(0), "amber")
        self.assertEqual(classify_buffer(-1), "red")

    def test_guardrail_rejects_hallucinated_text(self) -> None:
        res = analyze_trip("delhi-kanpur-varanasi", delay_minutes=75, transfer_time_min=35)
        fake_text = "Your train is delayed by 10 mins and arrives at 06:00 AM."
        self.assertFalse(verify_explanation(fake_text, res))


    def test_severe_delay_finds_later_feasible_backup(self) -> None:
        res = analyze_trip("delhi-kanpur-varanasi", delay_minutes=150, transfer_time_min=35)
        self.assertEqual(res["status"], "red")
        self.assertTrue(res["backup_feasible"])
        self.assertIsNotNone(res["recommended_backup"])
        # The 11:15 backup departs only 10 mins after ready+margin, so it must be skipped.
        self.assertEqual(res["recommended_backup"]["title"], "Take the 13:00 PM AC Volvo Coach")
        self.assertTrue(res["guardrail_verified"])

    def test_no_feasible_backup_available(self) -> None:
        res = analyze_trip("delhi-agra-jaipur", delay_minutes=150, transfer_time_min=35)
        self.assertEqual(res["status"], "red")
        self.assertFalse(res["backup_feasible"])
        self.assertIsNone(res["recommended_backup"])
        self.assertIn("No feasible backup available", res["explanation_text"])
        self.assertTrue(res["guardrail_verified"])

    def test_unknown_trip_raises_typed_error(self) -> None:
        with self.assertRaises(TripNotFoundError):
            analyze_trip("mumbai-pune-goa", delay_minutes=30, transfer_time_min=35)

    def test_negative_delay_rejected(self) -> None:
        with self.assertRaises(InvalidParameterError):
            analyze_trip("delhi-kanpur-varanasi", delay_minutes=-5, transfer_time_min=35)

    def test_delay_over_range_rejected(self) -> None:
        with self.assertRaises(InvalidParameterError):
            analyze_trip("delhi-kanpur-varanasi", delay_minutes=601, transfer_time_min=35)

    def test_negative_transfer_rejected(self) -> None:
        with self.assertRaises(InvalidParameterError):
            analyze_trip("delhi-kanpur-varanasi", delay_minutes=30, transfer_time_min=-1)

    def test_transfer_over_range_rejected(self) -> None:
        with self.assertRaises(InvalidParameterError):
            analyze_trip("delhi-kanpur-varanasi", delay_minutes=30, transfer_time_min=241)

    def test_malformed_delay_string_rejected(self) -> None:
        with self.assertRaises(InvalidParameterError):
            parse_int_param("delay", "abc", default=0)

    def test_parse_int_param_accepts_defaults_and_bounds(self) -> None:
        self.assertEqual(parse_int_param("delay", None, default=0), 0)
        self.assertEqual(parse_int_param("delay", "45", default=0), 45)
        self.assertEqual(parse_int_param("delay", "", default=90), 90)
        with self.assertRaises(InvalidParameterError):
            parse_int_param("delay", "700", default=0)


if __name__ == "__main__":
    unittest.main()
