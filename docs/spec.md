# Connection Saver MVP — Spec & Implementation Plan (Winter Hacks)

Product: DishaSaarthi, the winter connection saver. Hackathon submission
name: "DishaSaarthi — Connection Saver".

## 1. Problem

Winter fog in north India delays trains by 30–120+ minutes. Travelers holding a
train-then-bus multi-leg ticket cannot tell whether a delay breaks the onward
connection, because connection risk depends on the delayed arrival time plus the
real station-to-bus-stand transfer time, not just the delay itself. Travelers
are frequently offline in transit, so the answer must keep working without
connectivity.

## 2. Modes and scope (what "done" means)

DishaSaarthi is an offline-first Progressive Web App with two explicitly
separated data modes. Every API response, cached record, and rendered result
carries a `mode` field (`demo` | `live`) plus an origin label (`server` |
`cached` | `simulated` | `live`), so no output can be mistaken for another.

### 2.1 Demo Mode (MVP deliverable)

A deployed, installable web app that:

1. Opens and runs without internet once installed: the app shell is cached by a
   service worker, downloaded trip packs live in IndexedDB, and the connection
   calculation executes locally in the browser.
2. Lets a user pick a multi-leg sample trip, apply a fog delay with the fog
   slider or a manually entered delay (works offline), and set a transfer time.
3. Computes the connection buffer deterministically with identical Green
   (>= 45 min), Amber (0–44 min), Red (< 0 min) classification online and
   offline, from the Python engine online and its JavaScript mirror offline.
4. Recommends a backup leg that the traveler can actually catch (feasibility
   rule in section 6).
5. Shows a 3-line plain-language explanation strictly grounded in the computed
   times, verified by a guardrail check.
6. Plays the explanation as voice audio produced by Amazon Polly online
   (browser speech synthesis as the offline fallback, labeled as such).
7. Sends an SNS notification when a connection turns amber or red to a real
   subscribed endpoint; when offline, alerts are queued locally and flushed on
   reconnect.
8. Re-checks trips registered in DynamoDB on a schedule, publishing alerts only
   on status transitions, via EventBridge Scheduler.
9. Runs the backend on AWS serverless defined entirely in CDK.

Demo Mode honesty rules:

- Schedules come only from the verified sample timetable (existing presets,
  each leg labeled with route name and sample times) and are never presented as
  live data, whether served fresh or from cache.
- Every demo result includes `simulated: true`, a `data_source` of
  "DishaSaarthi verified sample timetable (simulated)", `last_updated`, and
  `confidence: "sample"`; when computed offline from a cached pack the origin is
  `cached` and the result additionally shows when the pack was downloaded.
- The UI renders a persistent "Simulated result — Demo Mode" badge on the
  status card, timeline, and explanation panel, and an "Offline · cached
  timetable (downloaded <age>)" badge when the numbers came from IndexedDB.

### 2.2 Live Mode (scaffolding now, providers later)

Live Mode is designed and wired end to end, but no live train or bus data is
claimed or shown until a real provider is connected and verified. Live Mode:

1. Uses browser geolocation, requested with an explicit permission prompt, to
   capture the traveler's coordinates; refusal or failure keeps Demo Mode active
   with a notice.
2. Runs the same deterministic engine, but sources its inputs from backend
   provider interfaces: train delay from a train-status provider, visibility
   from a weather provider, candidate departures from a bus-schedule provider.
3. Shows, for every live result: the data source per input, the last-updated
   timestamp, a confidence value, and whether the value is estimated.
4. Never fabricates live values. If a required provider is not connected or a
   call fails, the endpoint returns an explicit unavailable response (reason
   codes per provider) and the UI shows "No live provider connected" with the
   reason, offering Demo Mode. No fallback numbers stand in for live data.
5. Keeps all provider API keys on the backend only (section 4.4).
6. May cache its most recent weather/train snapshot per trip pack for offline
   reference, always labeled as a snapshot with its provider source and capture
  time — never as live.

Out of scope: user accounts, real ticketing, native mobile app, multi-region,
and connecting actual third-party providers before credentials exist.

## 3. Architecture

- Frontend: installable PWA (manifest + service worker + IndexedDB), single
  static page with a Demo/Live mode toggle, an online/offline indicator, and a
  "Download for Offline Travel" action. Hosting decision pending (section 9).
- API: API Gateway HTTP API v2 -> Lambda (Python 3.12) Event Functions on-demand.
  Routes: GET /api/analyze (Demo Mode), POST /api/live/analyze (Live Mode),
  POST /api/alert (also the flush target for queued offline alerts),
  GET /api/voice, GET /api/providers, GET /api/trips/{trip_id}/pack
  (trip-pack download for offline use; serves the verified sample pack until
  live providers exist).
- Engine: pure-Python deterministic cascade module shared by the Lambda handler,
  the local dev server, and unit tests. A JavaScript mirror of the same rules
  runs in the browser when offline; parity between the two is enforced by
  golden fixtures (section 5.4). The frontend mirror is never used for Live Mode.
- State, client side: IndexedDB (section 5.2). State, server side: DynamoDB
  table `DishaSaarthiTrips` (partition key trip_id, sort key timestamp):
  - Trip items: trip_id = `trip:<id>`, timestamp = `config`, holding legs,
    transfer defaults, backups. Seeded by CDK custom resource or seed script.
  - Snapshot items: trip_id = `<id>`, timestamp = UTC ISO, holding mode, origin,
    status, buffer, delay, explanation, data sources, last_alert_status.
- Alerts: SNS topic with an email subscription (address supplied by the user,
  wired as a CDK parameter). Lambda publishes only on amber/red. Offline-origin
  alerts are queued client-side and flushed to POST /api/alert on reconnect.
- Voice: Lambda calls `polly:SynthesizeSpeech` and returns audio/mpeg to
  /api/voice; offline, the browser uses speechSynthesis, labeled offline
  fallback.
- Schedule: EventBridge Scheduler schedule (rate 2h) targeting the Lambda with
  a `{"source":"app.schedule"}` payload; the Lambda reads trip items,
  re-analyzes each, compares to last_alert_status, publishes only on
  transitions.

## 4. Live Mode architecture

### 4.1 Client flow

- The Live Mode panel requests `navigator.geolocation.getCurrentPosition` behind
  a user-initiated button ("Use my location"), never on page load. Coordinates
  are sent to `POST /api/live/analyze` together with the trip template and are
  used only for the weather lookup; they are not stored.
- The Live panel renders provider status chips (weather, train status, bus
  schedules: connected / not connected) fetched from `/api/providers`, so the
  user can see what is live before running an analysis.

### 4.2 Provider interfaces (backend, Python Protocols)

All providers live behind typed interfaces in `src/providers/`. Each returns a
reading that carries its own provenance; the engine never invents the fields.

- `WeatherProvider.get_visibility(lat, lon) -> VisibilityReading` with
  `visibility_m`, `source`, `updated_at`, `confidence`, `estimated`.
- `TrainStatusProvider.get_train_status(train_no, journey_date) -> TrainStatus`
  with `delay_minutes`, `source`, `updated_at`, `confidence`, `estimated`.
- `BusScheduleProvider.get_departures(origin, destination, ready_after) ->
  list[BusDeparture]` each with `departure`, `arrival`, `route_name`, `source`,
  `updated_at`, `confidence`.

Implementations are registered in a provider registry keyed by env-configured
names. A `NullProvider` is the default for every interface and reports
`available: false` with reason `not_connected`; it returns no readings. Tests use
in-process stub providers that return readings with fixed provenance fields.

### 4.3 Composition and result provenance

- `POST /api/live/analyze` resolves providers from the registry. Required for a
  live analysis: TrainStatusProvider and BusScheduleProvider; weather
  visibility is optional (without it the UI says the delay comes from train
  status only and fog context is unavailable). If a required provider is a
  NullProvider, return HTTP 200 with `mode: "live"`, `live_available: false`,
  and per-provider `unavailable` reasons — not a partial analysis and no
  substitute numbers.
- If a provider call fails or times out (per-call budget 3 s), the endpoint
  returns `live_available: false` with the provider error code; it never falls
  back to demo numbers inside a live result.
- A successful live result carries `simulated: false`, per-leg `data_sources`
  (provider name and endpoint family), `last_updated` (max provider timestamp),
  `confidence` (minimum across inputs), and `estimated` (true if any provider
  marks its value estimated). Backup selection reuses the Demo feasibility rule
  against provider-returned departures.
- The explanation guardrail is extended for live results: the token check must
  also include the mode marker and each provider source name, and the UI badge
  shows "Live result — source: <providers>, updated <time>".

### 4.4 Secrets and provider credentials

- Provider API keys are AWS Secrets Manager secrets of the API-key type, one
  secret per provider, encrypted with a dedicated KMS key whose key policy
  grants decrypt only to the Lambda role (least-privilege IAM), with creation
  and use auditable in CloudTrail.
- The CDK stack passes only secret ARNs to the Lambda as environment
  variables. Plaintext keys never appear in code, git, client bundles, Lambda
  env vars, logs, or API responses. The Lambda fetches and decrypts each secret
  at first use and caches it in memory for the function lifetime; a fetch
  failure surfaces as the provider's `unavailable` reason, never as a raw key
  or stack trace.
- Until secrets exist, the registry contains NullProviders and Live Mode
  reports not connected. Connecting a provider = creating its secret, adding
  its implementation, registering the env-configured name, redeploying, and
  recording a verified live call in the README status table.

## 5. Offline-first PWA architecture

### 5.1 App shell and service worker

- `manifest.webmanifest`: name "DishaSaarthi — Connection Saver", short_name
  "DishaSaarthi", standalone display, theme and background colors matching the
  slate/ sky palette, and icon entries (192, 512, plus a maskable variant)
  generated as simple assets in-repo.
- `sw.js`, versioned by a build-time cache id: precaches the app shell
  (index.html, manifest, icons, offlineEngine.js). Fetch strategies:
  navigations and static assets use cache-first with a background update and a
  "New version available — reload" prompt; `/api/*` requests are network-only
  when online and never serve stale JSON from the HTTP cache — offline API
  needs are met from IndexedDB trip packs, not from cached responses, so no
  stale analysis is ever served silently.
- The service worker is registered only over HTTPS or localhost, so local dev
  (local_server.py) and the deployed origin both work; unregistering in other
  contexts keeps direct file:// use clean.

### 5.2 IndexedDB schema (client-side store)

Database `disha-saarthi`, versioned, accessed through a small dependency-free
wrapper with these stores:

- `tripPacks` (key: trip_id): the full offline unit — legs (train and bus
  schedules with route names and scheduled times), backup routes, default
  transfer time with its transfer note, latest user-entered delay override,
  last weather/train snapshot if any (each with source, updated_at, estimated),
  pack version, downloaded_at, and origin (`sample` until live packs exist).
- `alertQueue` (auto-increment id): queued alerts with payload (trip_id, delay,
  transfer, mode), created_at, attempt count, and last error.
- `meta`: lastSuccessfulSyncAt, active engine fixture version, service-worker
  cache id.

### 5.3 Trip packs and "Download for Offline Travel"

- Each trip selectable in the UI gets a "Download for Offline Travel" button.
  Online, it fetches `GET /api/trips/{trip_id}/pack`, which returns the
  verified sample pack (Demo Mode) now and, later, provider-sourced schedules
  with per-field provenance. Offline-first fallback for local dev: the same
  pack shape is generated locally from the sample timetable so the button is
  testable without the deployed API.
- The downloaded pack is stored in `tripPacks` with `downloaded_at`; the UI
  lists downloaded trips with their age and lets the user delete a pack.
- A pack is only used for Demo/offline analysis until live-provider packs
  exist; when they do, cached live-derived schedules keep their provider
  sources and capture times and are labeled cached snapshots, never live.

### 5.4 Offline engine and parity

- `offlineEngine.js` mirrors the deterministic rules of
  `src/engine/cascade.py`: buffer math, the 45/0 Green/Amber/Red thresholds,
  the 15-minute boarding-margin backup feasibility rule, the
  no-feasible-backup outcome, and the 3-line explanation builder with its
  token guardrail.
- Parity is enforced by golden fixtures: a Python test exports JSON fixtures
  (inputs and full expected results, including red-with-no-backup and
  severe-delay cases) into `tests/fixtures/`; the browser-side parity check
  loads the same fixtures and asserts the JavaScript mirror reproduces every
  expected result field. The fixture set fails the Python suite if regenerated
  outputs diverge from committed ones, so engine changes cannot ship without
  refreshing the mirror contract.
- Offline results are tagged `mode: "demo"`, `origin: "cached"`, `simulated:
  true` (sample packs) with `computed_offline: true`, and render the offline
  badge. Green/Amber/Red outcomes must match the online engine for identical
  inputs — that equivalence is the acceptance test for this phase.

### 5.5 Offline delay entry

- The fog slider remains available offline, and a manual numeric delay input
  ("Enter current delay") is added beside it. The entered value is validated
  with the same 0–600 range, stored on the pack record with its own
  updated_at, and used for the local computation; the explanation states the
  delay is user-entered, not observed. Any cached train-status snapshot stays
  visible next to the manual entry with its capture time and is never silently
  substituted for the entered value.

### 5.6 Alert queue and synchronization

- When the user triggers an alert while offline (or the POST fails), the
  request payload is enqueued in `alertQueue` and the UI shows a "queued — will
  send when online" state with a count badge.
- On `navigator.onLine` becoming true, on page load, and on manual "Sync now",
  queued alerts are flushed sequentially to `POST /api/alert`, each carrying
  its original created_at so the backend snapshot records the true queue time;
  successful flushes render the returned MessageId, permanent failures after
  retries surface their error text. Queue and alerting remain Demo Mode only
  until live providers exist, and alert emails state the mode and origin.
- No infrastructure changes are made for queuing in this phase: the existing
  route is the flush target.

### 5.7 Freshness and labeling

- Every cached record carries `downloaded_at` / `updated_at`, and every
  rendered offline result shows "Cached <age> ago" computed from those fields;
  packs older than a display threshold (12 h default) get a stale warning
  ("schedule may have changed — re-download when online").
- Labels are disjoint and exhaustive: `live` only for fresh provider-sourced
  values, `cached` for anything from IndexedDB (including live-derived
  snapshots, shown with their original provider source and capture time),
  `simulated` for sample-timetable results wherever computed. Nothing offline
  is ever labeled live.

### 5.8 Connectivity indicator

- A persistent pill uses `navigator.onLine` plus service-worker fetch outcomes:
  Online (green dot), Offline (gray dot, computed locally badge appears), and
  Syncing (spinner) during queue flush. State changes raise a toast so mode
  switches are never silent.

## 6. Engine rules (deterministic, unchanged unless noted)

- Buffer = scheduled departure of leg 2 minus (scheduled arrival of leg 1 +
  delay + transfer). Delay input is the fog slider or manual entry in Demo
  Mode and the train provider's `delay_minutes` in Live Mode; nothing else in
  the math changes, online or offline.
- Classification thresholds 45/0 stay exactly as implemented and tested in
  both the Python engine and the JavaScript mirror.
- Backup feasibility: recommend a backup only if its departure >= ready time +
  15 min boarding margin (implemented and tested in Day 1). If no candidate
  qualifies, `recommended_backup` is null, `backup_feasible: false`, and the
  explanation states no feasible backup is available. The same rule applies to
  provider-returned departures and to backups inside offline packs.
- Explanation guardrail stays token-based and must assert the feasibility
  verdict matches the backup shown; mode, origin, and source tokens are added
  for live and offline results (sections 4.3 and 5.4).

## 7. Implementation plan and status

Phase 0 — Repo hygiene (no behavior change) — DONE: repo on GitHub, baseline
commit `63c6bc6`, stray bytecode removed.

Phase 1 — Engine correctness — DONE (Day 1): feasibility rule, `backup_feasible`,
"No feasible backup available" line, typed validation errors, severe-delay and
no-feasible-backup tests; original tests unmodified and passing.

Phase 2 — API hardening — DONE (Day 1 + Day 2): strict parameter parsing and
clean JSON 400s for unknown trips and malformed/negative/out-of-range delay and
transfer in both the Lambda handler and local server; lazy boto3 clients. Day 2
completed the remaining items: SNS publishing gated to amber/red only (green
responses return `sns_notified: false` with `alert_skipped_reason:
green_status_no_alert`), the published MessageId surfaced on the alert route
only, snapshot persistence extended to write mode, origin, status, buffer,
delay, explanation, trigger, and `last_alert_status`, and stubbed-table tests
covering publish gating plus scheduled-path dedupe against
`last_alert_status`. Local tests run with stub DynamoDB/SNS clients and no AWS
credentials; persistence activates only when `TRIPS_TABLE` is configured in the
deployed function. The scheduled path still re-checks the single demo trip with
the fixed Day 1 inputs; the full DynamoDB trip registry and EventBridge
Scheduler swap remain Phase 7 work.

Phase 3 — Mode split and Live scaffolding
- Add `mode`, `simulated`, `origin`, `data_source`, `last_updated`,
  `confidence`, `estimated` to every analyze result; Demo Mode responses
  populated from the sample timetable as specified in section 2.1.
- Add `src/providers/` with the three Protocol interfaces, reading dataclasses,
  NullProvider implementations, and the env-keyed registry; no real provider
  implementations yet.
- Add `POST /api/live/analyze` and `GET /api/providers` returning the honest
  unavailable shape when only NullProviders are registered; tests with stub
  providers proving both the unavailable path and a fully-stubbed live path.
- Frontend: Demo/Live toggle; simulated badge on all Demo results; Live panel
  with permission-gated geolocation button, provider status chips, and the
  explicit "No live provider connected" state.

Phase 4 — Polly voice (Demo Mode)
- Add GET /api/voice?trip_id&delay&transfer: synthesize explanation text with
  Polly, return audio/mpeg bytes; CDK grants `polly:SynthesizeSpeech`.
- Frontend plays the blob online; offline it uses speechSynthesis labeled
  "offline fallback".

Phase 5 — Offline-first PWA
- Add `manifest.webmanifest`, icon assets, and `sw.js` with the caching
  strategies of section 5.1; register the worker; add the update prompt.
- Add the IndexedDB wrapper and stores of section 5.2.
- Implement `offlineEngine.js` with full rule parity (section 5.4) and export
  golden fixtures from the Python tests; wire the browser parity check.
- Add "Download for Offline Travel": `GET /api/trips/{trip_id}/pack` endpoint
  returning the sample pack (plus local-dev fallback), storage in
  `tripPacks`, pack list UI with age, delete, and stale warning.
- Add the offline delay entry (slider + validated manual input) with storage
  on the pack record and the user-entered disclosure in the explanation.
- Add the online/offline/syncing indicator and toasts.
- Acceptance: with the network disconnected (DevTools offline), the app
  installs, opens, lists downloaded packs, recomputes Green/Amber/Red results
  identical to the online engine for the same inputs, queues an alert, and
  flushes it when connectivity returns.

Phase 6 — Alert queue plumbing (client side)
- Implement the queue flush lifecycle of section 5.6 including retry counts,
  manual "Sync now", and MessageId rendering after flush. Server-side alert
  gating (amber/red only) lands with Phase 2 completion.

Phase 7 — Trip registry and scheduler
- Seed trip items into DynamoDB (CDK custom resource running the seed script).
- Replace the EventBridge Rule with an EventBridge Scheduler schedule; handler
  branch reads trip items, re-analyzes, compares stored last_alert_status,
  publishes only on transitions, writes the new status back.
- Tests for the dedupe branch with stubbed table.

Phase 8 — Frontend wiring and truth labels
- Replace the fake SNS button with the real POST /api/alert call rendering the
  returned MessageId or the queued state; alert emails state mode and origin.
- Add API base injection: write `env.js` (window.API_BASE_URL) next to the
  hosted index.html from the CDK stack output.
- Unify the offline JavaScript mirror with the new origin/provenance fields so
  online-offline labels can never disagree.

Phase 9 — Hosting and deployment
- Recommended: S3 bucket + CloudFront distribution in the same CDK stack,
  fully IaC-deployable, with correct cache headers (short or no cache for
  `sw.js` and `manifest.webmanifest`, long cache for hashed icons) so PWA
  updates propagate. Alternative if the user insists on Amplify branding:
  Amplify Hosting app pointed at the git repo.
- Add the SNS email subscription parameter; subscription confirmation is
  manual and must be recorded before claiming alerts work.
- Add Secrets Manager constructs for provider secrets (section 4.4).
- Synth, bootstrap if needed, deploy; capture stack outputs.

Phase 10 — Verification and README truth pass
- Runtime checks, each recorded with actual values: curl /api/analyze for
  green/amber/red inputs; /api/live/analyze returns the honest unavailable
  shape; /api/providers lists NullProviders as not connected; POST /api/alert
  returns MessageId; GET /api/voice returns audio bytes; GET
  /api/trips/{id}/pack returns the sample pack; DynamoDB scan shows snapshots
  with mode and origin; scheduler forced invocation transitions
  last_alert_status exactly once; SNS confirmation email received.
- Offline checks: DevTools offline — app opens from service worker, pack list
  renders, offline computation matches fixture outputs, manual delay entry
  works, alert queues and flushes on reconnect, every offline result shows the
  cached badge and none is labeled live; Lighthouse PWA installability passes.
- README rewritten to describe only what is deployed and verified, with a mode
  and origin table (Demo server / Demo cached / Live) and the 3-minute judge
  walkthrough including the offline segment.

## 8. Honesty contract (applies to every phase)

- A number is shown as live only if it came from a connected provider response;
  anything from IndexedDB is labeled cached with its age, sample-timetable
  results are labeled simulated, and offline results additionally show the
  offline badge. The three labels are mutually exclusive.
- Cached live-derived snapshots keep their provider source and capture time and
  are never relabeled live.
- No fake provider data, no demo values inside live results, no stale API JSON
  served from HTTP cache, and no provider status claims without a verified
  call.
- Every result states its mode, origin, source, last-updated time, confidence,
  and estimated flag.

## 9. Open decisions for the user

1. Product naming: resolved — DishaSaarthi with the "Connection Saver"
   tagline.
2. Hosting: S3 + CloudFront (recommended; required for clean service-worker
   cache-header control) or Amplify?
3. SNS endpoint: which email (or SMS number, noting SMS adds sender-ID steps)?
4. Region and AWS credentials/profile to deploy under (none verified yet).
5. Polly voice preference: standard voice (e.g. Joanna) or Indian-English
   neural voice (Aditi/Kajal; neural voices cost more)?
6. Live providers: which weather / train-status / bus-schedule services should
   the interfaces target first, and are API keys available? Until keys exist,
   Live Mode ships with NullProviders and honest unavailable states only.
7. Staleness threshold for cached packs: 12 h default warning — keep or change?
