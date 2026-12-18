"""Handler-level tests: clean JSON 400 responses instead of raw 500 errors."""

import json
import unittest

from src.handlers import lambda_handler


def _api_event(query: dict) -> dict:
    return {
        "rawPath": "/api/analyze",
        "requestContext": {"http": {"method": "GET"}},
        "queryStringParameters": query,
    }


class TestLambdaHandlerValidation(unittest.TestCase):
    def _body(self, response: dict) -> dict:
        return json.loads(response["body"])

    def test_valid_request_returns_analysis(self) -> None:
        resp = lambda_handler.handler(
            _api_event({"trip_id": "delhi-kanpur-varanasi", "delay": "0", "transfer": "35"}),
            None,
        )
        self.assertEqual(resp["statusCode"], 200)
        body = self._body(resp)
        self.assertEqual(body["status"], "green")
        self.assertEqual(body["buffer_minutes"], 55)

    def test_unknown_trip_returns_400(self) -> None:
        resp = lambda_handler.handler(
            _api_event({"trip_id": "mumbai-pune-goa", "delay": "0", "transfer": "35"}),
            None,
        )
        self.assertEqual(resp["statusCode"], 400)
        body = self._body(resp)
        self.assertEqual(body["error_code"], "trip_not_found")
        self.assertIn("Unknown trip_id", body["error"])

    def test_malformed_delay_returns_400(self) -> None:
        resp = lambda_handler.handler(
            _api_event({"trip_id": "delhi-kanpur-varanasi", "delay": "abc", "transfer": "35"}),
            None,
        )
        self.assertEqual(resp["statusCode"], 400)
        body = self._body(resp)
        self.assertEqual(body["error_code"], "invalid_parameter")
        self.assertIn("delay", body["error"])

    def test_negative_delay_returns_400(self) -> None:
        resp = lambda_handler.handler(
            _api_event({"trip_id": "delhi-kanpur-varanasi", "delay": "-10", "transfer": "35"}),
            None,
        )
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(self._body(resp)["error_code"], "invalid_parameter")

    def test_invalid_transfer_returns_400(self) -> None:
        resp = lambda_handler.handler(
            _api_event({"trip_id": "delhi-kanpur-varanasi", "delay": "30", "transfer": "999"}),
            None,
        )
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(self._body(resp)["error_code"], "invalid_parameter")

    def test_defaults_still_work(self) -> None:
        resp = lambda_handler.handler(_api_event({}), None)
        self.assertEqual(resp["statusCode"], 200)
        self.assertEqual(self._body(resp)["status"], "green")


class TestPackAndFixtureRoutes(unittest.TestCase):
    def _event(self, path: str, query: dict | None = None) -> dict:
        event = {"rawPath": path, "requestContext": {"http": {"method": "GET"}}}
        if query is not None:
            event["queryStringParameters"] = query
        return event

    def test_pack_route_returns_sample_pack(self) -> None:
        resp = lambda_handler.handler(
            self._event("/api/pack", {"trip_id": "delhi-agra-jaipur"}), None
        )
        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body["schema_version"], "pack-1")
        self.assertEqual(body["origin"], "simulated")
        self.assertTrue(body["simulated"])
        self.assertEqual(len(body["legs"]), 2)
        self.assertGreaterEqual(len(body["backups"]), 1)
        self.assertEqual(body["transfer_time_min"], 35)

    def test_pack_route_unknown_trip_returns_400(self) -> None:
        resp = lambda_handler.handler(
            self._event("/api/pack", {"trip_id": "mumbai-pune-goa"}), None
        )
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(json.loads(resp["body"])["error_code"], "trip_not_found")

    def test_fixtures_route_returns_parity_cases(self) -> None:
        resp = lambda_handler.handler(self._event("/api/fixtures"), None)
        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body["engine"], "cascade-v1")
        self.assertGreaterEqual(len(body["cases"]), 9)
        for case in body["cases"]:
            self.assertEqual(case["expected"]["mode"], "demo")
            self.assertNotIn("last_updated", case["expected"])


class TestAlertBodyRoute(unittest.TestCase):
    def test_alert_post_reads_json_body(self) -> None:
        event = {
            "rawPath": "/api/alert",
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps({"trip_id": "delhi-kanpur-varanasi", "delay": "75", "transfer": "35"}),
        }
        resp = lambda_handler.handler(event, None)
        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body["status"], "red")
        self.assertTrue(body["simulated"])
        self.assertEqual(body["origin"], "server")
        # No topic ARN is configured locally, so no MessageId is expected and
        # the response must not claim a notification was sent.
        self.assertNotIn("MessageId", body)
        self.assertFalse(body["sns_notified"])

    def test_alert_post_green_result_skips_notification(self) -> None:
        event = {
            "rawPath": "/api/alert",
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps({"trip_id": "delhi-kanpur-varanasi", "delay": "0", "transfer": "35"}),
        }
        resp = lambda_handler.handler(event, None)
        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body["status"], "green")
        self.assertFalse(body["sns_notified"])
        self.assertEqual(body["alert_skipped_reason"], "green_status_no_alert")
        self.assertNotIn("MessageId", body)

    def test_alert_post_bad_body_returns_400(self) -> None:
        event = {
            "rawPath": "/api/alert",
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps({"trip_id": "delhi-kanpur-varanasi", "delay": "oops"}),
        }
        resp = lambda_handler.handler(event, None)
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(json.loads(resp["body"])["error_code"], "invalid_parameter")


if __name__ == "__main__":
    unittest.main()
