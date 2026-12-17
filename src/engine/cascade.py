"""Deterministic multi-leg winter delay cascade & connection-buffer engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


SAFE_BUFFER_MIN = 45
TIME_FMT = "%H:%M"

MAX_DELAY_MIN = 600
MAX_TRANSFER_MIN = 240

MODE_DEMO = "demo"
ORIGIN_SERVER = "server"
ORIGIN_CACHED = "cached"
ORIGIN_SIMULATED = "simulated"
SAMPLE_DATA_SOURCE = "DishaSaarthi verified sample timetable (simulated)"
CONFIDENCE_SAMPLE = "sample"


class InvalidParameterError(ValueError):
    """Raised when a request parameter is malformed or out of range."""


class TripNotFoundError(ValueError):
    """Raised when a requested trip_id has no preset."""


def parse_int_param(
    name: str,
    raw: str | None,
    default: int,
    min_value: int = 0,
    max_value: int = MAX_DELAY_MIN,
) -> int:
    """Parse a user-supplied integer query parameter with strict validation."""
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InvalidParameterError(
            f"Parameter '{name}' must be an integer number of minutes, got: {raw!r}"
        ) from None
    if value < min_value:
        raise InvalidParameterError(
            f"Parameter '{name}' must be at least {min_value}, got: {value}"
        )
    if value > max_value:
        raise InvalidParameterError(
            f"Parameter '{name}' must be at most {max_value}, got: {value}"
        )
    return value



@dataclass(frozen=True)
class Leg:
    leg_id: str
    mode: str  # "rail" | "bus"
    route_name: str
    origin: str
    destination: str
    scheduled_dep: str  # HH:MM (24h)
    scheduled_arr: str  # HH:MM (24h)


@dataclass(frozen=True)
class BackupOption:
    option_id: str
    title: str
    mode: str
    departure: str
    arrival: str
    boarding_point: str
    reason: str


@dataclass(frozen=True)
class TripPreset:
    trip_id: str
    name: str
    demo_mode: bool
    transfer_time_min: int
    transfer_note: str
    legs: tuple[Leg, ...]
    backups: tuple[BackupOption, ...]


PRESET_TRIPS: dict[str, TripPreset] = {
    "delhi-kanpur-varanasi": TripPreset(
        trip_id="delhi-kanpur-varanasi",
        name="Delhi → Kanpur → Varanasi",
        demo_mode=True,
        transfer_time_min=35,
        transfer_note="Kanpur Central (CNB) platform exit to Jhakarkati ISBT Bus Stand",
        legs=(
            Leg(
                leg_id="leg-1",
                mode="rail",
                route_name="12560 Shiv Ganga Express",
                origin="New Delhi (NDLS)",
                destination="Kanpur Central (CNB)",
                scheduled_dep="02:00",
                scheduled_arr="08:00",
            ),
            Leg(
                leg_id="leg-2",
                mode="bus",
                route_name="09:30 AM UPSRTC Janrath AC",
                origin="Kanpur Jhakarkati ISBT",
                destination="Varanasi Cantt",
                scheduled_dep="09:30",
                scheduled_arr="15:30",
            ),
        ),
        backups=(
            BackupOption(
                option_id="bkp-1",
                title="Take the 11:15 AM Express Bus",
                mode="bus",
                departure="11:15",
                arrival="17:15",
                boarding_point="Kanpur Jhakarkati ISBT (Platform 4)",
                reason="Leaves 85 mins after your delayed arrival + 35-min transfer, giving a safe buffer.",
            ),
            BackupOption(
                option_id="bkp-2",
                title="Take the 13:00 PM AC Volvo Coach",
                mode="bus",
                departure="13:00",
                arrival="18:45",
                boarding_point="Kanpur Jhakarkati ISBT (Bay 2)",
                reason="Extra 105-min cushion if dense fog pushes train delay past 3 hours.",
            ),
        ),
    ),
    "delhi-agra-jaipur": TripPreset(
        trip_id="delhi-agra-jaipur",
        name="Delhi → Agra → Jaipur",
        demo_mode=True,
        transfer_time_min=35,
        transfer_note="Agra Cantt (AGC) to Idgah Bus Stand",
        legs=(
            Leg(
                leg_id="leg-1",
                mode="rail",
                route_name="12002 Bhopal Shatabdi",
                origin="New Delhi (NDLS)",
                destination="Agra Cantt (AGC)",
                scheduled_dep="06:00",
                scheduled_arr="07:50",
            ),
            Leg(
                leg_id="leg-2",
                mode="bus",
                route_name="09:20 AM RSRTC Express",
                origin="Agra Idgah Bus Stand",
                destination="Jaipur Sindhi Camp",
                scheduled_dep="09:20",
                scheduled_arr="13:50",
            ),
        ),
        backups=(
            BackupOption(
                option_id="bkp-1",
                title="Take the 11:00 AM RSRTC Deluxe Bus",
                mode="bus",
                departure="11:00",
                arrival="15:30",
                boarding_point="Agra Idgah Bus Stand",
                reason="Safe fallback if Yamuna fog delays morning Shatabdi arrival past 08:45.",
            ),
        ),
    ),
}


def _parse_time(hhmm: str) -> datetime:
    return datetime.strptime(hhmm, TIME_FMT)


def _format_time(dt: datetime) -> str:
    return dt.strftime(TIME_FMT)


def _format_12h(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def fog_delay_from_visibility(visibility_m: int | None) -> int:
    """Map corridor visibility (meters) to expected winter fog delay in minutes."""
    if visibility_m is None:
        return 0
    if visibility_m < 150:
        return 90
    if visibility_m < 300:
        return 60
    if visibility_m < 600:
        return 30
    return 0


def classify_buffer(buffer_min: int) -> str:
    """Return connection status: green (45+), amber (0-44), or red (<0)."""
    if buffer_min >= SAFE_BUFFER_MIN:
        return "green"
    if buffer_min >= 0:
        return "amber"
    return "red"


BOARDING_MARGIN_MIN = 15


def analyze_trip(
    trip_id: str = "delhi-kanpur-varanasi",
    delay_minutes: int = 0,
    transfer_time_min: int | None = None,
    visibility_m: int | None = None,
) -> dict[str, Any]:
    """Compute deterministic connection buffer, status, backup, and verified explanation."""
    if trip_id is None or not isinstance(trip_id, str) or not trip_id.strip():
        raise InvalidParameterError("Parameter 'trip_id' must be a non-empty string.")

    if transfer_time_min is not None:
        transfer_time_min = int(transfer_time_min)
        if transfer_time_min < 0:
            raise InvalidParameterError(
                f"Parameter 'transfer' must be at least 0, got: {transfer_time_min}"
            )
        if transfer_time_min > MAX_TRANSFER_MIN:
            raise InvalidParameterError(
                f"Parameter 'transfer' must be at most {MAX_TRANSFER_MIN}, got: {transfer_time_min}"
            )

    delay_minutes = int(delay_minutes)
    if delay_minutes < 0:
        raise InvalidParameterError(
            f"Parameter 'delay' must be at least 0, got: {delay_minutes}"
        )
    if delay_minutes > MAX_DELAY_MIN:
        raise InvalidParameterError(
            f"Parameter 'delay' must be at most {MAX_DELAY_MIN}, got: {delay_minutes}"
        )

    if trip_id not in PRESET_TRIPS:
        raise TripNotFoundError(f"Unknown trip_id: {trip_id}")

    preset = PRESET_TRIPS[trip_id]
    leg1, leg2 = preset.legs[0], preset.legs[1]
    effective_transfer = preset.transfer_time_min if transfer_time_min is None else transfer_time_min
    total_delay_min = delay_minutes

    leg1_sched_arr = _parse_time(leg1.scheduled_arr)
    leg1_est_arr = leg1_sched_arr + timedelta(minutes=total_delay_min)
    ready_for_leg2 = leg1_est_arr + timedelta(minutes=effective_transfer)

    leg2_sched_dep = _parse_time(leg2.scheduled_dep)
    if leg2_sched_dep < _parse_time(leg1.scheduled_dep):
        leg2_sched_dep += timedelta(days=1)

    buffer_min = int((leg2_sched_dep - ready_for_leg2).total_seconds() // 60)
    status = classify_buffer(buffer_min)

    # A backup is only catchable if it departs at least BOARDING_MARGIN_MIN after
    # the traveler is ready at the boarding point; otherwise it is skipped.
    recommended_backup = None
    for bkp in preset.backups:
        bkp_dep = _parse_time(bkp.departure)
        if bkp_dep >= ready_for_leg2 + timedelta(minutes=BOARDING_MARGIN_MIN):
            recommended_backup = asdict(bkp)
            break
    backup_feasible = recommended_backup is not None

    result: dict[str, Any] = {
        "trip_id": preset.trip_id,
        "trip_name": preset.name,
        "demo_mode": preset.demo_mode,
        "mode": MODE_DEMO,
        "origin": ORIGIN_SERVER,
        "simulated": True,
        "data_source": SAMPLE_DATA_SOURCE,
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "confidence": CONFIDENCE_SAMPLE,
        "estimated": False,
        "computed_offline": False,
        "delay_minutes": total_delay_min,
        "visibility_m": visibility_m,
        "transfer_time_min": effective_transfer,
        "transfer_note": preset.transfer_note,
        "leg1": {
            **asdict(leg1),
            "estimated_arr": _format_time(leg1_est_arr),
            "estimated_arr_12h": _format_12h(leg1_est_arr),
        },
        "leg2": {
            **asdict(leg2),
            "scheduled_dep_12h": _format_12h(leg2_sched_dep),
            "ready_at_terminal": _format_time(ready_for_leg2),
            "ready_at_terminal_12h": _format_12h(ready_for_leg2),
        },
        "buffer_minutes": buffer_min,
        "status": status,
        "backup_feasible": backup_feasible,
        "recommended_backup": recommended_backup if status != "green" else None,
        "all_backups": [asdict(b) for b in preset.backups],
    }

    lines = build_verified_explanation(result)
    result["explanation_lines"] = lines
    result["explanation_text"] = " ".join(lines)
    result["guardrail_verified"] = verify_explanation(result["explanation_text"], result)
    return result


def build_trip_pack(trip_id: str) -> dict[str, Any]:
    """Build a downloadable offline trip pack from the verified sample timetable."""
    if trip_id not in PRESET_TRIPS:
        raise TripNotFoundError(f"Unknown trip_id: {trip_id}")
    preset = PRESET_TRIPS[trip_id]
    return {
        "schema_version": "pack-1",
        "trip_id": preset.trip_id,
        "name": preset.name,
        "mode": MODE_DEMO,
        "origin": ORIGIN_SIMULATED,
        "simulated": True,
        "source": SAMPLE_DATA_SOURCE,
        "confidence": CONFIDENCE_SAMPLE,
        "transfer_time_min": preset.transfer_time_min,
        "transfer_note": preset.transfer_note,
        "legs": [asdict(leg) for leg in preset.legs],
        "backups": [asdict(bkp) for bkp in preset.backups],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# Deterministic parity cases shared by the Python golden fixtures and the
# JavaScript offline-engine tests. Every case must be reproducible offline.
FIXTURE_CASES: tuple[dict[str, Any], ...] = (
    {"trip_id": "delhi-kanpur-varanasi", "delay": 0, "transfer": 35},
    {"trip_id": "delhi-kanpur-varanasi", "delay": 30, "transfer": 35},
    {"trip_id": "delhi-kanpur-varanasi", "delay": 75, "transfer": 35},
    {"trip_id": "delhi-kanpur-varanasi", "delay": 150, "transfer": 35},
    {"trip_id": "delhi-kanpur-varanasi", "delay": 150, "transfer": 10},
    {"trip_id": "delhi-agra-jaipur", "delay": 0, "transfer": 35},
    {"trip_id": "delhi-agra-jaipur", "delay": 45, "transfer": 35},
    {"trip_id": "delhi-agra-jaipur", "delay": 150, "transfer": 35},
    {"trip_id": "delhi-agra-jaipur", "delay": 90, "transfer": 60},
)

# Result fields that vary per run and are therefore excluded from parity checks.
VOLATILE_RESULT_FIELDS = ("last_updated",)


def export_fixtures() -> dict[str, Any]:
    """Export golden fixtures: inputs plus full engine results minus volatile fields."""
    cases = []
    for case in FIXTURE_CASES:
        result = analyze_trip(
            trip_id=case["trip_id"],
            delay_minutes=case["delay"],
            transfer_time_min=case["transfer"],
        )
        for field in VOLATILE_RESULT_FIELDS:
            result.pop(field, None)
        cases.append({"input": dict(case), "expected": result})
    return {"engine": "cascade-v1", "provenance_version": 1, "cases": cases}


def build_verified_explanation(result: dict[str, Any]) -> list[str]:
    """Generate a strict 3-line plain-language explanation grounded in computed math."""
    leg1 = result["leg1"]
    leg2 = result["leg2"]
    delay = result["delay_minutes"]
    transfer = result["transfer_time_min"]
    buf = result["buffer_minutes"]
    status = result["status"]
    bkp = result["recommended_backup"]

    line1 = (
        f"Your {leg1['route_name']} is delayed by {delay} mins, "
        f"so it will reach {leg1['destination']} around {leg1['estimated_arr_12h']}."
    )
    line2 = (
        f"Adding {transfer} mins to reach {leg2['origin']} puts you at the bus stand by "
        f"{leg2['ready_at_terminal_12h']}."
    )

    if status == "green":
        line3 = (
            f"You still have a safe {buf}-min buffer for your {leg2['scheduled_dep_12h']} bus."
        )
    elif status == "amber":
        bkp_hint = f" Keep {bkp['title']} ready as backup." if bkp else ""
        line3 = (
            f"Connection is tight with only {buf} mins buffer for your {leg2['scheduled_dep_12h']} bus.{bkp_hint}"
        )
    else:
        missed_by = abs(buf)
        if bkp:
            line3 = (
                f"You will miss your {leg2['scheduled_dep_12h']} bus by {missed_by} mins."
                f" {bkp['title']} instead."
            )
        else:
            line3 = (
                f"You will miss your {leg2['scheduled_dep_12h']} bus by {missed_by} mins."
                " No feasible backup available."
            )

    return [line1, line2, line3]


def verify_explanation(text: str, result: dict[str, Any]) -> bool:
    """Guardrail check: ensure key computed facts appear accurately in the explanation."""
    required_tokens = [
        str(result["delay_minutes"]),
        str(result["transfer_time_min"]),
        result["leg1"]["estimated_arr_12h"],
        result["leg2"]["ready_at_terminal_12h"],
        result["leg2"]["scheduled_dep_12h"],
    ]
    return all(token in text for token in required_tokens)
