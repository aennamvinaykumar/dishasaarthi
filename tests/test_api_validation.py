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


if __name__ == "__main__":
    unittest.main()
