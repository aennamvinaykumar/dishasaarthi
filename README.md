# DishaSaarthi — Winter Rail & Bus Delay Cascade Explainer

**Built for WeMakeDevs & AWS Builder Center Winter Hacks 2026**

DishaSaarthi helps winter travelers in India see whether a fog-delayed train will
break their onward bus or train connection—accounting for real station-to-bus-stand
transfer times—and recommends the best backup route with a verified plain-language
explanation.

## Where AWS fits

The backend is defined entirely in AWS CDK (`infra/dishasaarthi_stack.py`) and runs
serverless on AWS once deployed: API Gateway HTTP API in front of a Python Lambda
running the deterministic cascade engine, DynamoDB for trip and snapshot storage,
SNS for amber/red alerts, and an EventBridge rule for scheduled re-checks.

## Feature status (implemented vs. verified)

Nothing below has been deployed to AWS yet. CDK synthesis is the only cloud-side
check performed so far; no stack has been deployed and no AWS resources exist for
this project.

Implemented and covered by locally passing tests (41 Python unit tests plus the
9-case JavaScript/Python engine parity suite):

- Deterministic multi-leg connection-buffer engine with Green (>= 45 min),
  Amber (0–44 min), Red (< 0 min missed) classification and a 15-minute
  boarding-margin backup feasibility rule.
- Analyze API (`GET /api/analyze`, also exposed locally by `local_server.py`)
  accepting `trip_id`, `delay`, and `transfer`, returning the full result with
  provenance fields (`mode`, `origin`, `simulated`, `data_source`,
  `last_updated`, `confidence`).
- Strict request validation with clean JSON 400 responses (`trip_not_found`,
  `invalid_parameter`) in both the Lambda handler and the local server.
- Alert gating: `POST /api/alert` publishes to SNS only for Amber or Red
  results, surfaces the returned SNS MessageId, and reports
  `green_status_no_alert` with `sns_notified: false` for Green results.
- Snapshot persistence (AWS-only path): each analysis writes a DynamoDB
  snapshot item with mode, origin, status, buffer, delay, explanation, trigger,
  and `last_alert_status`. Local tests verify this against stubbed table/SNS
  clients and never require AWS credentials.
- Scheduled re-check gating: the EventBridge-triggered path publishes only on
  an Amber/Red status transition versus the last recorded alerted status.
- Offline-first PWA: service worker app shell, IndexedDB trip packs, a
  JavaScript mirror of the engine with golden-fixture parity, offline delay
  entry, alert queue, and simulated/cached provenance labels.

Implemented in code but not yet verified against a deployment:

- The AWS CDK stack itself (`infra/dishasaarthi_stack.py`): DynamoDB table,
  SNS topic, Lambda, API Gateway HTTP API routes, and the EventBridge schedule.
  `cdk synth` succeeds; deploy is deliberately not done yet.
- SNS email delivery: no topic or subscription exists until deployment, and the
  subscription email parameter is still unconfirmed (spec section 9).
- Polly voice, EventBridge Scheduler (the trip registry it reads), live provider
  interfaces, and hosting remain later spec phases, not current features.

Not claimed anywhere in this project: live train, bus, or weather data. All
schedules are the verified sample timetable and every result is labeled
`simulated` Demo Mode with its data source, timestamp, and `sample` confidence.

## Quick Start (Local MVP)
```powershell
python -m unittest discover -s tests
python local_server.py
```
Then open `http://localhost:8000` in your browser. Local runs do not need AWS
credentials; DynamoDB and SNS paths activate only inside the deployed Lambda.

## Deployment prerequisites (still outstanding)

- AWS account, region, and a credentials profile; `cdk bootstrap` for that
  region/environment.
- The SNS subscription email address as a CDK parameter, plus manual
  confirmation of the subscription email after deploy.
- Decision on hosting (spec section 9 recommends S3 + CloudFront in the same
  stack) before frontend deploy.
