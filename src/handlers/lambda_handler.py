"""AWS Lambda handler for DishaSaarthi (API Gateway + DynamoDB + SNS + EventBridge)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any

from src.engine.cascade import (
    MAX_DELAY_MIN,
    MAX_TRANSFER_MIN,
    InvalidParameterError,
    TripNotFoundError,
    analyze_trip,
    build_trip_pack,
    export_fixtures,
    parse_int_param,
)

dynamodb = None
sns = None


def _get_dynamodb():
    # Imported lazily so local tests never require boto3 or AWS credentials.
    global dynamodb
    if dynamodb is None:
        import boto3

        dynamodb = boto3.resource("dynamodb")
    return dynamodb


def _get_sns():
    global sns
    if sns is None:
        import boto3

        sns = boto3.client("sns")
    return sns


TRIPS_TABLE = os.environ.get("TRIPS_TABLE", "")
ALERT_TOPIC_ARN = os.environ.get("ALERT_TOPIC_ARN", "")

# Alerts are published only when the connection is at risk; a safe (green)
# result never notifies the subscriber.
ALERT_STATUSES = ("amber", "red")


def _response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        },
        "body": json.dumps(body),
    }


def _error_response(status_code: int, error_code: str, message: str) -> dict[str, Any]:
    return _response(
        status_code,
        {"error": message, "error_code": error_code, "service": "DishaSaarthi"},
    )


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    # EventBridge scheduled re-check trigger
    if event.get("source") == "aws.events":
        return _handle_scheduled_check()

    # API Gateway HTTP API v2 request
    route_key = event.get("rawPath", "")
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    if method == "OPTIONS":
        return _response(200, {"ok": True})

    # Offline trip-pack download (Demo Mode sample pack; no live provider data)
    if route_key.endswith("/api/pack") or route_key.endswith("/pack"):
        qs_pack = event.get("queryStringParameters") or {}
        pack_trip_id = qs_pack.get("trip_id") or "delhi-kanpur-varanasi"
        try:
            return _response(200, build_trip_pack(pack_trip_id))
        except TripNotFoundError as exc:
            return _error_response(400, "trip_not_found", str(exc))

    # Offline-engine parity fixtures (shared with the browser-side tests)
    if route_key.endswith("/api/fixtures") or route_key.endswith("/fixtures"):
        return _response(200, export_fixtures())

    qs = event.get("queryStringParameters") or {}
    body_params: dict[str, Any] = {}
    raw_body = event.get("body")
    if raw_body:
        try:
            parsed_body = json.loads(raw_body)
            if isinstance(parsed_body, dict):
                body_params = parsed_body
        except json.JSONDecodeError:
            body_params = {}

    def param(name: str) -> str | None:
        if name in body_params:
            return str(body_params[name])
        return qs.get(name)

    trip_id = param("trip_id") or "delhi-kanpur-varanasi"
    try:
        delay = parse_int_param("delay", param("delay"), default=0,
                                 min_value=0, max_value=MAX_DELAY_MIN)
        transfer = parse_int_param(
            "transfer", param("transfer"), default=35,
            min_value=0, max_value=MAX_TRANSFER_MIN,
        )
        result = analyze_trip(trip_id=trip_id, delay_minutes=delay, transfer_time_min=transfer)
    except TripNotFoundError as exc:
        return _error_response(400, "trip_not_found", str(exc))
    except InvalidParameterError as exc:
        return _error_response(400, "invalid_parameter", str(exc))

    is_alert_route = route_key.endswith("/api/alert") or route_key.endswith("/alert")
    table = _table_if_configured()
    last_alert_status = _latest_last_alert_status(table, trip_id)

    notified = False
    message_id: str | None = None
    if is_alert_route:
        result["alert_requested"] = True
        if result["status"] in ALERT_STATUSES:
            message_id = _publish_sns(result)
            notified = bool(message_id)
        else:
            result["alert_skipped_reason"] = "green_status_no_alert"
        result["sns_notified"] = notified
        if message_id:
            result["MessageId"] = message_id

    _persist_snapshot(
        result,
        trigger="alert-request" if is_alert_route else "api-request",
        table=table,
        last_alert_status=result["status"] if notified else last_alert_status,
    )

    return _response(200, result)


def _handle_scheduled_check() -> dict[str, Any]:
    """EventBridge re-check: analyze, publish only on amber/red transitions."""
    result = analyze_trip("delhi-kanpur-varanasi", delay_minutes=75, transfer_time_min=35)
    table = _table_if_configured()
    last_alert_status = _latest_last_alert_status(table, result["trip_id"])

    published = False
    message_id: str | None = None
    if result["status"] in ALERT_STATUSES and result["status"] != last_alert_status:
        message_id = _publish_sns(result)
        published = bool(message_id)
        # Without a configured topic the status is not recorded as alerted, so a
        # later run with a real topic still publishes.
        new_last_alert_status = result["status"] if published else last_alert_status
    else:
        new_last_alert_status = last_alert_status

    _persist_snapshot(
        result,
        trigger="eventbridge-schedule",
        table=table,
        last_alert_status=new_last_alert_status,
    )

    return {
        "status": "scheduled_check_complete",
        "connection_status": result["status"],
        "sns_notified": published,
        "alert_status": result["status"],
        "last_alert_status": new_last_alert_status,
    }


def _table_if_configured():
    if not TRIPS_TABLE:
        return None
    return _get_dynamodb().Table(TRIPS_TABLE)


def _latest_last_alert_status(table, trip_id: str) -> str | None:
    """Read the last alerted status from the newest snapshot, failing soft."""
    if table is None:
        return None
    try:
        response = table.query(
            KeyConditionExpression="trip_id = :tid",
            ExpressionAttributeValues={":tid": trip_id},
            ScanIndexForward=False,
            Limit=1,
        )
    except Exception:
        return None
    items = response.get("Items") or []
    if items and items[0].get("last_alert_status"):
        return items[0]["last_alert_status"]
    return None


def _persist_snapshot(result: dict[str, Any], trigger: str, table=None, last_alert_status: str | None = None) -> None:
    """Write an analysis snapshot when running in AWS; local runs skip this."""
    if table is None:
        return
    table.put_item(
        Item={
            "trip_id": result["trip_id"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "trigger": trigger,
            "mode": result.get("mode"),
            "origin": result.get("origin"),
            "status": result["status"],
            "buffer_minutes": result["buffer_minutes"],
            "delay_minutes": result["delay_minutes"],
            "explanation_text": result["explanation_text"],
            "last_alert_status": last_alert_status,
        }
    )


def _publish_sns(result: dict[str, Any]) -> str | None:
    """Publish an SNS alert; safe/green results are never sent."""
    if result["status"] not in ALERT_STATUSES:
        return None
    if not ALERT_TOPIC_ARN:
        return None
    response = _get_sns().publish(
        TopicArn=ALERT_TOPIC_ARN,
        Subject=f"DishaSaarthi Alert [{result['status'].upper()}]: {result['trip_name']}",
        Message=result["explanation_text"],
    )
    return response.get("MessageId")
