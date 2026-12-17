/* Frontend parity tests: offlineEngine.js must reproduce the Python golden fixtures.
 * Run with: node frontend/tests/run_tests.js
 */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const engine = require("../offlineEngine.js");
const fixturePath = path.resolve(__dirname, "..", "..", "tests", "fixtures", "cascade_fixtures.json");
const fixtures = JSON.parse(fs.readFileSync(fixturePath, "utf8"));

// Offline results may differ from server results only in these fields; the
// offline engine asserts its own values for them (cached origin, offline flag).
const OFFLINE_ONLY_FIELDS = ["origin", "computed_offline", "last_updated"];

let failures = 0;

function checkCase(fixtureCase) {
  const input = fixtureCase.input;
  const expected = fixtureCase.expected;
  const pack = engine.buildSamplePack(input.trip_id);
  const result = engine.analyzeFromPack(pack, {
    delayMinutes: input.delay,
    transferMinutes: input.transfer,
    origin: "cached",
    lastUpdated: expected.last_updated,
  });

  try {
    assert.equal(result.origin, "cached", "offline origin must be cached");
    assert.equal(result.computed_offline, true, "offline computation flag");
    for (const key of Object.keys(expected)) {
      if (OFFLINE_ONLY_FIELDS.indexOf(key) !== -1) continue;
      assert.deepEqual(
        JSON.parse(JSON.stringify(result[key])),
        expected[key],
        `field mismatch: ${key} for input ${JSON.stringify(input)}`
      );
    }
    console.log(`ok   ${input.trip_id} delay=${input.delay} transfer=${input.transfer}`);
  } catch (err) {
    failures += 1;
    console.error(`FAIL ${input.trip_id} delay=${input.delay} transfer=${input.transfer}`);
    console.error(`     ${err.message}`);
  }
}

fixtures.cases.forEach(checkCase);

// Label rule: computed offline from a stored pack -> cached; computed from the
// built-in sample fallback without a download -> simulated; never "live".
assert.equal(
  engine.analyzeFromPack(
    Object.assign(engine.buildSamplePack("delhi-kanpur-varanasi"), { downloaded_at: "2026-01-01T00:00:00Z" }),
    { delayMinutes: 0 }
  ).origin,
  "cached"
);
assert.equal(
  engine.analyzeFromPack(engine.buildSamplePack("delhi-kanpur-varanasi"), { delayMinutes: 0 }).origin,
  "simulated"
);
console.log("ok   offline origin labels (cached for stored packs, simulated for sample fallback)");

// Classification thresholds must mirror the Python engine exactly.
assert.equal(engine.classifyBuffer(45), "green");
assert.equal(engine.classifyBuffer(44), "amber");
assert.equal(engine.classifyBuffer(0), "amber");
assert.equal(engine.classifyBuffer(-1), "red");
console.log("ok   classifyBuffer thresholds (45 green / 0 amber / -1 red)");

// Invalid inputs must throw the same way the Python engine's typed errors do.
assert.throws(() => engine.analyzeFromPack(engine.buildSamplePack("delhi-kanpur-varanasi"), {
  delayMinutes: -5,
}), /delay/);
assert.throws(() => engine.analyzeFromPack(engine.buildSamplePack("delhi-kanpur-varanasi"), {
  delayMinutes: 601,
}), /delay/);
assert.throws(() => engine.analyzeFromPack(engine.buildSamplePack("delhi-kanpur-varanasi"), {
  transferMinutes: 241,
}), /transfer/);
assert.throws(() => engine.buildSamplePack("mumbai-pune-goa"), /Unknown trip_id/);
console.log("ok   validation errors mirror the Python typed errors");

if (failures > 0) {
  console.error(`\n${failures} fixture case(s) failed.`);
  process.exit(1);
}
console.log(`\nAll offline-engine parity tests passed (${fixtures.cases.length} fixture cases).`);
