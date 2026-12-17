# DishaSaarthi — Winter Rail & Bus Delay Cascade Explainer

**Built for WeMakeDevs & AWS Builder Center Winter Hacks 2026**

DishaSaarthi helps winter travelers in India see whether a fog-delayed train will break their onward bus or train connection—accounting for real station-to-bus-stand transfer times—and recommends the best backup route with a verified plain-language & voice alert.

## Features (MVP)
- **Multi-leg Connection Risk Engine:** Deterministic transfer-buffer & delay cascade math (Green ≥ 45m, Amber 0–44m, Red < 0m missed).
- **Interactive Fog / Delay Simulator (Demo Mode):** Test how winter fog turns a safe Delhi → Kanpur → Varanasi trip into a broken connection and see the ranked backup (*"Take the 11:15 AM Express Bus"*).
- **3-Line Verified Plain-Language Explanation + Voice Alert:** Strictly grounded in computed times (zero hallucinated schedules), with **Amazon Polly** voice synthesis.
- **AWS Serverless Architecture:** AWS Amplify (frontend), API Gateway + AWS Lambda (cascade engine), Amazon DynamoDB (trips & snapshots), Amazon EventBridge (scheduled re-checks), Amazon SNS (SMS/Email alerts), Amazon Polly (voice), provisioned via **AWS CDK (Python)**.

## Quick Start (Local MVP)
```powershell
python -m unittest discover -s tests
python local_server.py
```
Then open `http://localhost:8000` in your browser.
