"""AWS Lambda handler for DishaSaarthi (API Gateway + DynamoDB + SNS + EventBridge)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any

import boto3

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
    global dynamodb
    if dynamodb is None:
        dynamodb = boto3.resource("dynamodb")
    return dynamodb


def _get_sns():
    global sns
    if sns is None:
        sns = boto3.client("sns")
    return sns


TRIPS_TABLE = os.environ.get("TRIPS_TABLE", "")
ALERT_TOPIC_ARN = os.environ.get("ALERT_TOPIC_ARN", "")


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
        result = analyze_trip("delhi-kanpur-varanasi", delay_minutes=75, transfer_time_min=35)
        _persist_snapshot(result, trigger="eventbridge-schedule")
        if result["status"] == "red":
            _publish_sns(result)
        return {"status": "scheduled_check_complete", "connection_status": result["status"]}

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

    _persist_snapshot(result, trigger="api-request")

    if route_key.endswith("/alert") or method == "POST":
        message_id = _publish_sns(result)
        result["sns_notified"] = True
        if message_id:
            result["MessageId"] = message_id

    return _response(200, result)


def _persist_snapshot(result: dict[str, Any], trigger: str) -> None:
    if not TRIPS_TABLE:
        return
    table = _get_dynamodb().Table(TRIPS_TABLE)
    table.put_item(
        Item={
            "trip_id": result["trip_id"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "trigger": trigger,
            "status": result["status"],
            "buffer_minutes": result["buffer_minutes"],
            "delay_minutes": result["delay_minutes"],
            "explanation_text": result["explanation_text"],
        }
    )


def _publish_sns(result: dict[str, Any]) -> str | None:
    if not ALERT_TOPIC_ARN:
        return None
    response = _get_sns().publish(
        TopicArn=ALERT_TOPIC_ARN,
        Subject=f"DishaSaarthi Alert [{result['status'].upper()}]: {result['trip_name']}",
        Message=result["explanation_text"],
    )
    return response.get("MessageId")
