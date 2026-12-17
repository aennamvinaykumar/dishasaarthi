/* DishaSaarthi offline engine: JavaScript mirror of src/engine/cascade.py.
 *
 * Parity with the Python engine is enforced by tests/fixtures/cascade_fixtures.json
 * (see frontend/tests/run_tests.js). Any rule change must be regenerated there.
 */

(function (root) {
  const SAFE_BUFFER_MIN = 45;
  const BOARDING_MARGIN_MIN = 15;
  const MAX_DELAY_MIN = 600;
  const MAX_TRANSFER_MIN = 240;
  const SAMPLE_DATA_SOURCE = "DishaSaarthi verified sample timetable (simulated)";

  class InvalidParameterError extends Error {}
  class TripNotFoundError extends Error {}

  function parseHM(hhmm) {
    const parts = hhmm.split(":");
    return Number(parts[0]) * 60 + Number(parts[1]);
  }

  function fmt12(minutes) {
    const total = ((minutes % 1440) + 1440) % 1440;
    const h24 = Math.floor(total / 60);
    const mm = String(total % 60).padStart(2, "0");
    const suffix = h24 >= 12 ? "PM" : "AM";
    const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
    return `${h12}:${mm} ${suffix}`;
  }

  function fmt24(minutes) {
    const total = ((minutes % 1440) + 1440) % 1440;
    const h = String(Math.floor(total / 60)).padStart(2, "0");
    const m = String(total % 60).padStart(2, "0");
    return `${h}:${m}`;
  }

  function classifyBuffer(bufferMin) {
    if (bufferMin >= SAFE_BUFFER_MIN) return "green";
    if (bufferMin >= 0) return "amber";
    return "red";
  }

  // Local sample-pack fallback: identical data to build_trip_pack() in Python.
  const SAMPLE_PACKS = {
    "delhi-kanpur-varanasi": {
      schema_version: "pack-1",
      trip_id: "delhi-kanpur-varanasi",
      name: "Delhi → Kanpur → Varanasi",
      mode: "demo",
      origin: "simulated",
      simulated: true,
      source: SAMPLE_DATA_SOURCE,
      confidence: "sample",
      transfer_time_min: 35,
      transfer_note: "Kanpur Central (CNB) platform exit to Jhakarkati ISBT Bus Stand",
      legs: [
        {
          leg_id: "leg-1",
          mode: "rail",
          route_name: "12560 Shiv Ganga Express",
          origin: "New Delhi (NDLS)",
          destination: "Kanpur Central (CNB)",
          scheduled_dep: "02:00",
          scheduled_arr: "08:00",
        },
        {
          leg_id: "leg-2",
          mode: "bus",
          route_name: "09:30 AM UPSRTC Janrath AC",
          origin: "Kanpur Jhakarkati ISBT",
          destination: "Varanasi Cantt",
          scheduled_dep: "09:30",
          scheduled_arr: "15:30",
        },
      ],
      backups: [
        {
          option_id: "bkp-1",
          title: "Take the 11:15 AM Express Bus",
          mode: "bus",
          departure: "11:15",
          arrival: "17:15",
          boarding_point: "Kanpur Jhakarkati ISBT (Platform 4)",
          reason:
            "Leaves 85 mins after your delayed arrival + 35-min transfer, giving a safe buffer.",
        },
        {
          option_id: "bkp-2",
          title: "Take the 13:00 PM AC Volvo Coach",
          mode: "bus",
          departure: "13:00",
          arrival: "18:45",
          boarding_point: "Kanpur Jhakarkati ISBT (Bay 2)",
          reason: "Extra 105-min cushion if dense fog pushes train delay past 3 hours.",
        },
      ],
    },
    "delhi-agra-jaipur": {
      schema_version: "pack-1",
      trip_id: "delhi-agra-jaipur",
      name: "Delhi → Agra → Jaipur",
      mode: "demo",
      origin: "simulated",
      simulated: true,
      source: SAMPLE_DATA_SOURCE,
      confidence: "sample",
      transfer_time_min: 35,
      transfer_note: "Agra Cantt (AGC) to Idgah Bus Stand",
      legs: [
        {
          leg_id: "leg-1",
          mode: "rail",
          route_name: "12002 Bhopal Shatabdi",
          origin: "New Delhi (NDLS)",
          destination: "Agra Cantt (AGC)",
          scheduled_dep: "06:00",
          scheduled_arr: "07:50",
        },
        {
          leg_id: "leg-2",
          mode: "bus",
          route_name: "09:20 AM RSRTC Express",
          origin: "Agra Idgah Bus Stand",
          destination: "Jaipur Sindhi Camp",
          scheduled_dep: "09:20",
          scheduled_arr: "13:50",
        },
      ],
      backups: [
        {
          option_id: "bkp-1",
          title: "Take the 11:00 AM RSRTC Deluxe Bus",
          mode: "bus",
          departure: "11:00",
          arrival: "15:30",
          boarding_point: "Agra Idgah Bus Stand",
          reason: "Safe fallback if Yamuna fog delays morning Shatabdi arrival past 08:45.",
        },
      ],
    },
  };

  function buildSamplePack(tripId) {
    const template = SAMPLE_PACKS[tripId];
    if (!template) {
      throw new TripNotFoundError(`Unknown trip_id: ${tripId}`);
    }
    return JSON.parse(JSON.stringify(template));
  }

  function validateParams(delayMinutes, transferMinutes) {
    const delay = Number(delayMinutes);
    if (!Number.isInteger(delay) || delay < 0 || delay > MAX_DELAY_MIN) {
      throw new InvalidParameterError(
        `Parameter 'delay' must be an integer between 0 and ${MAX_DELAY_MIN}, got: ${delayMinutes}`
      );
    }
    const transfer = Number(transferMinutes);
    if (!Number.isInteger(transfer) || transfer < 0 || transfer > MAX_TRANSFER_MIN) {
      throw new InvalidParameterError(
        `Parameter 'transfer' must be an integer between 0 and ${MAX_TRANSFER_MIN}, got: ${transferMinutes}`
      );
    }
    return { delay: delay, transfer: transfer };
  }

  function analyzeFromPack(pack, options) {
    const opts = options || {};
    const origin = opts.origin || (pack.downloaded_at ? "cached" : "simulated");
    const computedOffline = opts.computedOffline !== undefined ? opts.computedOffline : true;
    const { delay, transfer } = validateParams(
      opts.delayMinutes !== undefined ? opts.delayMinutes : 0,
      opts.transferMinutes !== undefined
        ? opts.transferMinutes
        : pack.transfer_time_min !== undefined
          ? pack.transfer_time_min
          : 35
    );

    const leg1 = pack.legs[0];
    const leg2 = pack.legs[1];
    const leg1SchedArr = parseHM(leg1.scheduled_arr);
    const leg1SchedDep = parseHM(leg1.scheduled_dep);
    let leg2Dep = parseHM(leg2.scheduled_dep);
    if (leg2Dep < leg1SchedDep) leg2Dep += 1440;

    const leg1EstArr = leg1SchedArr + delay;
    const readyForLeg2 = leg1EstArr + transfer;
    const bufferMin = leg2Dep - readyForLeg2;
    const status = classifyBuffer(bufferMin);

    let recommendedBackup = null;
    for (const bkp of pack.backups) {
      if (parseHM(bkp.departure) >= readyForLeg2 + BOARDING_MARGIN_MIN) {
        recommendedBackup = Object.assign({}, bkp);
        break;
      }
    }
    const backupFeasible = recommendedBackup !== null;
    const showBackup = status !== "green" ? recommendedBackup : null;

    const line1 =
      `Your ${leg1.route_name} is delayed by ${delay} mins, ` +
      `so it will reach ${leg1.destination} around ${fmt12(leg1EstArr)}.`;
    const line2 =
      `Adding ${transfer} mins to reach ${leg2.origin} puts you at the bus stand by ` +
      `${fmt12(readyForLeg2)}.`;
    let line3;
    if (status === "green") {
      line3 = `You still have a safe ${bufferMin}-min buffer for your ${fmt12(leg2Dep)} bus.`;
    } else if (status === "amber") {
      const hint = showBackup ? ` Keep ${showBackup.title} ready as backup.` : "";
      line3 = `Connection is tight with only ${bufferMin} mins buffer for your ${fmt12(leg2Dep)} bus.${hint}`;
    } else {
      const missedBy = Math.abs(bufferMin);
      if (showBackup) {
        line3 =
          `You will miss your ${fmt12(leg2Dep)} bus by ${missedBy} mins. ${showBackup.title} instead.`;
      } else {
        line3 =
          `You will miss your ${fmt12(leg2Dep)} bus by ${missedBy} mins. No feasible backup available.`;
      }
    }
    const explanationLines = [line1, line2, line3];
    const explanationText = explanationLines.join(" ");

    const result = {
      trip_id: pack.trip_id,
      trip_name: pack.name,
      demo_mode: true,
      mode: "demo",
      origin: origin,
      simulated: true,
      data_source: pack.source || SAMPLE_DATA_SOURCE,
      last_updated:
        opts.lastUpdated || pack.downloaded_at || pack.generated_at || new Date().toISOString(),
      confidence: pack.confidence || "sample",
      estimated: false,
      computed_offline: computedOffline,
      delay_minutes: delay,
      visibility_m: null,
      transfer_time_min: transfer,
      transfer_note: pack.transfer_note,
      leg1: Object.assign({}, leg1, {
        estimated_arr: fmt24(leg1EstArr),
        estimated_arr_12h: fmt12(leg1EstArr),
      }),
      leg2: Object.assign({}, leg2, {
        scheduled_dep_12h: fmt12(leg2Dep),
        ready_at_terminal: fmt24(readyForLeg2),
        ready_at_terminal_12h: fmt12(readyForLeg2),
      }),
      buffer_minutes: bufferMin,
      status: status,
      backup_feasible: backupFeasible,
      recommended_backup: showBackup,
      all_backups: pack.backups.map((b) => Object.assign({}, b)),
      explanation_lines: explanationLines,
      explanation_text: explanationText,
      guardrail_verified: verifyExplanation(explanationText, {
        delay_minutes: delay,
        transfer_time_min: transfer,
        leg1: { estimated_arr_12h: fmt12(leg1EstArr) },
        leg2: {
          ready_at_terminal_12h: fmt12(readyForLeg2),
          scheduled_dep_12h: fmt12(leg2Dep),
        },
      }),
    };
    return result;
  }

  function verifyExplanation(text, facts) {
    const tokens = [
      String(facts.delay_minutes),
      String(facts.transfer_time_min),
      facts.leg1.estimated_arr_12h,
      facts.leg2.ready_at_terminal_12h,
      facts.leg2.scheduled_dep_12h,
    ];
    return tokens.every((token) => text.indexOf(token) !== -1);
  }

  const engine = {
    InvalidParameterError: InvalidParameterError,
    TripNotFoundError: TripNotFoundError,
    classifyBuffer: classifyBuffer,
    buildSamplePack: buildSamplePack,
    analyzeFromPack: analyzeFromPack,
    sampleTripIds: Object.keys(SAMPLE_PACKS),
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = engine;
  } else {
    root.OfflineEngine = engine;
  }
})(typeof self !== "undefined" ? self : this);
