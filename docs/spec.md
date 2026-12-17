# Connection Saver MVP — Spec & Implementation Plan (Winter Hacks)

Product: DishaSaarthi, the winter connection saver. Hackathon submission
name: "DishaSaarthi — Connection Saver".

## 1. Problem

Winter fog in north India delays trains by 30–120+ minutes. Travelers holding a
train-then-bus multi-leg ticket cannot tell whether a delay breaks the onward
connection, because connection risk depends on the delayed arrival time plus the
real station-to-bus-stand transfer time, not just the delay itself.

## 2. MVP scope (what "done" means)

A deployed, demonstrable web app that:

1. Lets a user pick a multi-leg demo trip, apply a fog delay and a transfer time.
2. Computes the connection buffer deterministically and classifies it
   green (>= 45 min), amber (0–44 min), red (< 0 min missed).
3. Recommends a backup leg that the traveler can actually catch (feasibility rule
   in section 4).
4. Shows a 3-line plain-language explanation strictly grounded in the computed
   times, verified by a guardrail check.
5. Plays the explanation as voice audio produced by Amazon Polly in the cloud
   (browser speech synthesis only as an offline fallback).
6. Sends an SNS notification when a connection turns amber or red, to a real
   subscribed endpoint.
7. Re-checks trips registered in DynamoDB on a schedule, publishing alerts only
   when a trip's status changes (no repeat alerts), via EventBridge Scheduler.
8. Runs the whole backend on AWS serverless (Lambda, HTTP API, DynamoDB, SNS,
   EventBridge Scheduler, Polly) defined entirely in CDK, deployable with one
   `cdk deploy`.

Out of scope for the MVP: live train/RTI data feeds, user accounts, real
ticketing, mobile app, multi-region.

## 3. Architecture

- Frontend: single static page. Hosting decision pending (section 6).
- API: API Gateway HTTP API v2 -> Lambda (Python 3.12) Event Functions on-demand.
  Routes: GET /api/analyze, POST /api/alert, GET /api/voice.
- Engine: pure-Python deterministic cascade module shared by the Lambda handler,
  the local dev server, and unit tests. Single source of truth; the frontend's
  JavaScript mirror is a fallback only and must be marked as such in the UI.
- State: DynamoDB table `DishaSaarthiTrips` (partition key trip_id, sort key
  timestamp). Item shapes:
  - Trip items: trip_id = `trip:<id>`, timestamp = `config`, holding legs,
    transfer defaults, backups. Seeded by CDK custom resource or a seed script;
    the engine reads presets from code at deploy time and from the table once
    scheduled checks are active.
  - Snapshot items: trip_id = `<id>`, timestamp = UTC ISO, holding status,
    buffer, delay, explanation, last_alert_status.
- Alerts: SNS topic with an email subscription (address supplied by the user,
  wired as a CDK parameter). Lambda publishes only on amber/red.
- Voice: Lambda calls `polly:SynthesizeSpeech` (standard voice, mp3) and returns
  audio to /api/voice; frontend plays it as a blob.
- Schedule: EventBridge Scheduler schedule (rate 2h) targeting the Lambda with a
  `{"source":"app.schedule"}` payload; the Lambda reads trip items, re-analyzes
  each, compares to `last_alert_status`, publishes only on transitions.

## 4. Engine rules (deterministic, unchanged unless noted)

- Buffer = scheduled departure of leg 2 minus (scheduled arrival of leg 1 +
  delay + transfer).
- Classification thresholds 45/0 stay exactly as implemented and tested.
- Backup feasibility (new rule, fixes the identified bug): recommend a backup
  only if its departure >= ready time + 15 min boarding margin. If no preset
  backup qualifies, set `recommended_backup` to null and set a new field
  `backup_feasible: false` with an explanation line stating no listed backup
  can be caught and suggesting the next-day or later options; the UI shows this
  state distinctly instead of a misleading backup card.
- Explanation guardrail stays token-based and must also assert the feasibility
  verdict matches the backup shown.

## 5. Implementation plan

Phase 0 — Repo hygiene (no behavior change)
- `git init`, commit current tree (respecting .gitignore), delete stray
  __pycache__ dirs from disk before committing.
- Add `cdk.out/`, `.cdk.staging/`, `node_modules/` guards already present;
  verify nothing generated is committed.

Phase 1 — Engine correctness
- Implement backup feasibility rule and `backup_feasible` field.
- Add tests: severe delay Delhi (120 min) expects backup_feasible=false or the
  13:00 backup; Agra trip severe delay expects no feasible backup; amber case
  for the Agra trip; unknown trip_id raises a typed error.
- Re-run full suite; all previous tests must still pass unmodified.

Phase 2 — API hardening
- Input validation in the Lambda handler and local server: unknown trip_id,
  non-integer or out-of-range delay/transfer (0–600 min) return JSON 400 with an
  error message; engine exceptions never leak as 500 stacks.
- /api/alert publishes only when status is amber or red; response includes the
  SNS publish confirmation (MessageId) so the UI can show real feedback.
- Add handler unit tests with stubbed boto3 (moto or monkeypatched clients)
  covering: analyze path, alert path (publish called / not called), scheduled
  path with no status change (no publish).

Phase 3 — Polly voice
- Add GET /api/voice?trip_id&delay&transfer: analyze, synthesize explanation
  text with Polly, return audio/mpeg bytes.
- CDK: grant `polly:SynthesizeSpeech` to the Lambda.
- Frontend: voice button fetches /api/voice, plays the blob; falls back to
  browser speechSynthesis on error, labeled "offline fallback".

Phase 4 — Trip registry and scheduler
- Seed trip items into DynamoDB (CDK custom resource running the seed script).
- Replace the EventBridge Rule with an EventBridge Scheduler schedule; handler
  branch reads trip items, re-analyzes, compares stored last_alert_status,
  publishes only on transitions, and writes the new status back.
- Tests for the dedupe branch with stubbed table.

Phase 5 — Frontend wiring
- Replace the fake SNS button with a real POST /api/alert call rendering the
  returned MessageId or error.
- Add API base injection: at deploy time, write `env.js` (window.API_BASE_URL)
  next to the hosted index.html from the CDK stack output.
- Mark the offline JavaScript engine mirror as "Offline fallback" in the UI
  when it is used.

Phase 6 — Hosting and deployment
- Recommended: S3 bucket + CloudFront distribution in the same CDK stack,
  fully IaC-deployable (bucket website config replaced by CloudFront origin).
  Alternative if the user insists on Amplify branding: Amplify Hosting app
  pointed at the git repo once Phase 0 lands; needs repo push access.
- Add an SNS email subscription parameter to the stack; subscription
  confirmation is manual (check inbox) and must be recorded as done before
  claiming alerts work.
- Synth, bootstrap if needed, deploy; capture stack outputs.

Phase 7 — Verification and README truth pass
- Runtime checks, each recorded with actual values: curl /api/analyze for
  green/amber/red inputs; POST /api/alert returns MessageId; GET /api/voice
  returns audio bytes; DynamoDB scan shows snapshots with expected statuses;
  scheduler forced invocation transitions last_alert_status exactly once; SNS
  confirmation email received.
- README rewritten to describe only what is deployed and verified; demo script
  (3-minute judge walkthrough) added.

## 6. Open decisions for the user

1. Product naming: resolved — project renamed from KohraRoute to DishaSaarthi;
   outward-facing tagline remains "Connection Saver".
2. Hosting: S3 + CloudFront (recommended, one-command CDK deploy) or Amplify?
3. SNS endpoint: which email (or SMS number, noting SMS adds sender-ID steps)?
4. Region and AWS credentials/profile to deploy under (none verified yet).
5. Polly voice preference: a single standard neural-free voice (e.g. Joanna)
   or Indian-English neural voice (Aditi/Kajal; neural voices cost more)?
