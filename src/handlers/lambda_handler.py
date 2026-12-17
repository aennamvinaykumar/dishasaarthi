"""AWS Lambda handler for DishaSaarthi (API Gateway + DynamoDB + SNS + EventBridge)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any

import boto3

from src.engine.cascade import analyze_trip

dynamodb = boto3.resource("dynamodb")
sns = boto3.client("sns")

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

    qs = event.get("queryStringParameters") or {}
    trip_id = qs.get("trip_id", "delhi-kanpur-varanasi")
    delay = int(qs.get("delay", "0"))
    transfer = int(qs.get("transfer", "35"))

    result = analyze_trip(trip_id=trip_id, delay_minutes=delay, transfer_time_min=transfer)
    _persist_snapshot(result, trigger="api-request")

    if route_key.endswith("/alert") or method == "POST":
        _publish_sns(result)
        result["sns_notified"] = True

    return _response(200, result)


def _persist_snapshot(result: dict[str, Any], trigger: str) -> None:
    if not TRIPS_TABLE:
        return
    table = dynamodb.Table(TRIPS_TABLE)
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


def _publish_sns(result: dict[str, Any]) -> None:
    if not ALERT_TOPIC_ARN:
        return
    sns.publish(
        TopicArn=ALERT_TOPIC_ARN,
        Subject=f"DishaSaarthi Alert [{result['status'].upper()}]: {result['trip_name']}",
        Message=result["explanation_text"],
    )
