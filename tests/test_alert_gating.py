"""Alert gating and DynamoDB snapshot persistence tests (stubbed AWS clients)."""

import json
import unittest

from src.handlers import lambda_handler


class StubSNS:
    def __init__(self):
        self.published = []

    def publish(self, **kwargs):
        self.published.append(kwargs)
        return {"MessageId": "msg-123"}


class StubTable:
    def __init__(self, items=None):
        self.items = items or []
        self.put_items = []

    def query(self, **kwargs):
        return {"Items": self.items}

    def put_item(self, **kwargs):
        self.put_items.append(kwargs["Item"])


class AlertGatingTestBase(unittest.TestCase):
    def setUp(self):
        self._saved = (
            lambda_handler.TRIPS_TABLE,
            lambda_handler.ALERT_TOPIC_ARN,
            lambda_handler._get_dynamodb,
            lambda_handler._get_sns,
        )
        self.sns = StubSNS()

        class StubDynamoResource:
            def __init__(self, table):
                self._table = table

            def Table(self, name):
                return self._table

        self.table = StubTable()
        lambda_handler.TRIPS_TABLE = "TestTripsTable"
        lambda_handler.ALERT_TOPIC_ARN = "arn:aws:sns:us-east-1:000000000000:TestTopic"
        lambda_handler._get_dynamodb = lambda: StubDynamoResource(self.table)
        lambda_handler._get_sns = lambda: self.sns

    def tearDown(self):
        (
            lambda_handler.TRIPS_TABLE,
            lambda_handler.ALERT_TOPIC_ARN,
            lambda_handler._get_dynamodb,
            lambda_handler._get_sns,
        ) = self._saved

    @staticmethod
    def _alert_event(delay: str) -> dict:
        return {
            "rawPath": "/api/alert",
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps(
                {"trip_id": "delhi-kanpur-varanasi", "delay": delay, "transfer": "35"}
            ),
        }

    def _run_alert(self, delay: str) -> dict:
        resp = lambda_handler.handler(self._alert_event(delay), None)
        self.assertEqual(resp["statusCode"], 200)
        return json.loads(resp["body"])


class TestApiAlertGating(AlertGatingTestBase):
    def test_green_alert_is_not_published(self) -> None:
        body = self._run_alert("0")
        self.assertEqual(body["status"], "green")
        self.assertFalse(body["sns_notified"])
        self.assertNotIn("MessageId", body)
        self.assertEqual(body["alert_skipped_reason"], "green_status_no_alert")
        self.assertEqual(self.sns.published, [])

    def test_amber_alert_is_published_once_with_message_id(self) -> None:
        body = self._run_alert("30")  # buffer 25 -> amber
        self.assertEqual(body["status"], "amber")
        self.assertTrue(body["sns_notified"])
        self.assertEqual(body["MessageId"], "msg-123")
        self.assertEqual(len(self.sns.published), 1)
        published = self.sns.published[0]
        self.assertEqual(published["TopicArn"], lambda_handler.ALERT_TOPIC_ARN)
        self.assertIn("[AMBER]", published["Subject"])
        self.assertIn("Connection is tight", published["Message"])

    def test_red_alert_is_published_once_with_message_id(self) -> None:
        body = self._run_alert("75")  # buffer -20 -> red
        self.assertEqual(body["status"], "red")
        self.assertTrue(body["sns_notified"])
        self.assertEqual(body["MessageId"], "msg-123")
        self.assertEqual(len(self.sns.published), 1)
        self.assertIn("[RED]", self.sns.published[0]["Subject"])

    def test_non_alert_post_does_not_publish(self) -> None:
        event = {
            "rawPath": "/api/analyze",
            "requestContext": {"http": {"method": "POST"}},
            "body": json.dumps(
                {"trip_id": "delhi-kanpur-varanasi", "delay": "75", "transfer": "35"}
            ),
        }
        resp = lambda_handler.handler(event, None)
        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertNotIn("sns_notified", body)
        self.assertEqual(self.sns.published, [])


class TestSnapshotPersistence(AlertGatingTestBase):
    def test_alert_request_persists_snapshot_with_mode_and_origin(self) -> None:
        body = self._run_alert("30")
        self.assertEqual(len(self.table.put_items), 1)
        item = self.table.put_items[0]
        self.assertEqual(item["trip_id"], "delhi-kanpur-varanasi")
        self.assertEqual(item["trigger"], "alert-request")
        self.assertEqual(item["status"], body["status"])
        self.assertEqual(item["mode"], "demo")
        self.assertEqual(item["origin"], "server")
        self.assertEqual(item["buffer_minutes"], body["buffer_minutes"])
        self.assertEqual(item["delay_minutes"], 30)
        self.assertIn("explanation_text", item)
        # The alerted status is recorded so the scheduled path can dedupe.
        self.assertEqual(item["last_alert_status"], "amber")

    def test_analyze_request_persists_snapshot_without_alerting(self) -> None:
        event = {
            "rawPath": "/api/analyze",
            "requestContext": {"http": {"method": "GET"}},
            "queryStringParameters": {
                "trip_id": "delhi-kanpur-varanasi", "delay": "0", "transfer": "35"
            },
        }
        resp = lambda_handler.handler(event, None)
        self.assertEqual(resp["statusCode"], 200)
        self.assertEqual(len(self.table.put_items), 1)
        item = self.table.put_items[0]
        self.assertEqual(item["trigger"], "api-request")
        self.assertEqual(item["status"], "green")
        self.assertEqual(self.sns.published, [])

    def test_no_snapshot_written_when_table_not_configured(self) -> None:
        lambda_handler.TRIPS_TABLE = ""
        resp = lambda_handler.handler(self._alert_event("75"), None)
        self.assertEqual(resp["statusCode"], 200)
        self.assertEqual(self.table.put_items, [])
        # Without a table the status is not recorded as alerted; the publish
        # attempt still happens for a red result when the topic exists.
        self.assertEqual(len(self.sns.published), 1)


class TestScheduledCheckDedupe(AlertGatingTestBase):
    def _run_schedule(self) -> dict:
        resp = lambda_handler.handler({"source": "aws.events"}, None)
        self.assertEqual(resp.get("status"), "scheduled_check_complete")
        return resp

    def test_first_red_check_publishes_and_records_status(self) -> None:
        out = self._run_schedule()
        self.assertEqual(out["connection_status"], "red")
        self.assertTrue(out["sns_notified"])
        self.assertEqual(out["last_alert_status"], "red")
        self.assertEqual(len(self.sns.published), 1)

    def test_repeated_red_check_is_deduped(self) -> None:
        self.table.items = [{"trip_id": "delhi-kanpur-varanasi", "last_alert_status": "red"}]
        out = self._run_schedule()
        self.assertFalse(out["sns_notified"])
        self.assertEqual(out["last_alert_status"], "red")
        self.assertEqual(self.sns.published, [])

    def test_transition_from_green_records_new_status(self) -> None:
        self.table.items = [{"trip_id": "delhi-kanpur-varanasi", "last_alert_status": "amber"}]
        out = self._run_schedule()
        self.assertTrue(out["sns_notified"])
        self.assertEqual(out["last_alert_status"], "red")
        self.assertEqual(len(self.sns.published), 1)


if __name__ == "__main__":
    unittest.main()
