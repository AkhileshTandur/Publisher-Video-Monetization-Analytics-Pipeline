# Publisher Video Monetization Analytics Pipeline

A complete local synthetic-data project: Python generator → MongoDB raw events → PostgreSQL marts → pandas analysis → scikit-learn gradient boosting → price-floor backtest → executive dashboard.

## Run

Requires Python 3.13, Docker Desktop (Linux containers), and PowerShell.

```powershell
./start.ps1
```

Open **http://127.0.0.1:8090**. Default run: 90 days × 3,000 events = 270,000 events. Startup installs dependencies, starts isolated databases, executes the complete pipeline, writes reports, and serves the dashboard. No previous project is required.

To start only the dashboard after a completed run:

```powershell
./.venv/Scripts/python -m app.server
```

To run another dataset:

```powershell
./.venv/Scripts/python -m app.pipeline --days 90 --events-per-day 10000 --dataset larger-v1
```

MongoDB uses port 17017; PostgreSQL uses port 15433. Override `MONGO_URI` and `DATABASE_URL` for remote deployments. Local PostgreSQL credentials are `publisher` / `publisher_local_demo`, database `monetization`. These are demo credentials. Services bind only to loopback. Stop databases with `docker compose stop`; volumes preserve data.

## Explore

- Dashboard: KPIs, actual/predicted fill chart, device/format table, unfilled-request reasons, interactive price floor, and downloadable results.
- `reports/executive_summary.md`: plain-language monetization review.
- `reports/latest.json`: full measured results, validation dates, baseline accuracy, simulation curves, and throughput.
- `reports/daily_metrics.csv`: daily device/format/ad-unit mart for further pandas analysis.
- SQL view `monetization_metrics`: fill rate and eCPM from additive counts and revenue.

## Definitions and modeling

An event is an ad request with an optional served impression, not a mixture of request and impression log records. Fill = impressions / requests. eCPM = revenue / impressions × 1,000; revenue is stored in dollars. Unfilled requests partition into timeout, no bid, and below-floor outcomes. Empty denominators become SQL NULL.

Generation is deterministic given dataset parameters. MongoDB IDs make repeated ingestion idempotent. Daily PostgreSQL replacement is transactional; restart replays days safely. Reusing a dataset name with different parameters is rejected. Avoid concurrent writers to the same dataset. Batches hold at most 10,000 raw events; mart aggregation keeps only small grouped chunks. Reports include a conservative sample of at most 2,000 video events per day for simulation (lexicographic event-ID order, not a statistical random sample).

The forecast predicts publisher-level daily fill using weekday and strictly lagged fill features. Earlier days train the model, seven subsequent days select leaf count, and the final 14 days are untouched during model selection. Evaluation is rolling **one-day-ahead**: observed prior test-day fill is available for the following day's prediction. This is not a single 14-day-ahead forecast. A lag-seven seasonal baseline is reported alongside model MAPE. No current-day timeout or fill features leak into prediction.

The synthetic auction is second-price with a reserve: payment = max(second bid, floor) when the highest bid clears the floor. Video floor candidates are selected using training-day revenue under a 2% **relative** fill-loss constraint; results are then measured on held-out days. The dashboard distinguishes relative fill loss from percentage-point loss. This mechanism does not model first-price auctions, bidder adaptation, or causal live revenue lift.

## Validation

```powershell
./.venv/Scripts/python -m pytest -q
```

Tests cover deterministic generation, unique IDs, count/revenue conservation, hand-calculated auction economics, monotone fill, chronological holdout, database connectivity, report API, and downloads. Run the pipeline first for integration tests. The browser smoke test can be run with Node and Playwright installed:

```powershell
npm install
npx playwright install chromium
npm test
```

## AWS deployment assets

`Dockerfile` packages the batch pipeline. `infra/aws.yaml` defines an ECS Fargate task, CloudWatch logs, secret injection, and an EventBridge Scheduler schedule (disabled by default). Supply an ECR image, private subnets, security groups, and Secrets Manager ARNs for existing MongoDB and PostgreSQL deployments. This template does not provision databases or networking. With customer-managed KMS keys, extend the execution role with the needed decrypt permission. Container report files are ephemeral; the complete report is also persisted in PostgreSQL.

The scheduled task replays the configured synthetic dataset idempotently. It is a demonstration batch schedule, not a production incremental streaming consumer. Enabling it incurs AWS compute/database/network costs. The template has not been deployed or load-tested on AWS.

References: [AWS scheduled ECS tasks](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/tasks-scheduled-eventbridge-scheduler.html), [scikit-learn gradient boosting](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html).

## Honest performance claims

The supplied resume numbers are hypotheses, not hard-coded success criteria. Inspect the generated report for actual MAPE, eCPM lift, fill loss, and local throughput. The default demo does **not** establish 5M events/day on AWS. Setting `--events-per-day 5000000 --days 90` requests 450M total events and substantial storage; do not use that command casually. A production benchmark should measure one-day throughput, peak memory, durable storage, retries, and AWS cost independently of model history generation.

For a separate single-day benchmark, use an unused dataset name:

```powershell
./.venv/Scripts/python -m app.benchmark --events 5000000 --dataset scale-5m-v1
```

This writes five million raw documents and requires corresponding disk space and time. Results go to `reports/benchmark.json`; no forecasting run is required for this command.

The Flask server is a local development UI, not a production authenticated service. All generated traffic and revenue are synthetic; recommendations require validation against real publisher data.
