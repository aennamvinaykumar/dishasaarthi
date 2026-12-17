import unittest

from src.engine.cascade import analyze_trip, classify_buffer, verify_explanation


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


if __name__ == "__main__":
    unittest.main()
