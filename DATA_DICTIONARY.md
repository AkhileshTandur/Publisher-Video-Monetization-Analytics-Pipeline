# Data dictionary

## MongoDB: `publisher.events`

| Field | Meaning |
| --- | --- |
| `_id` | Deterministic dataset/day/ordinal request identifier |
| `dataset` | Immutable generator configuration namespace |
| `day`, `timestamp` | Synthetic UTC event day and timestamp |
| `device` | CTV, Mobile, or Desktop |
| `format` | video or display; CTV is video in this generator |
| `ad_unit` | preroll, midroll, or banner |
| `eligible` | Auction eligible after timeout/no-bid outcomes |
| `highest_bid`, `second_bid` | Synthetic bids in CPM dollars |
| `impression` | 1 if served at the baseline $1 CPM floor, otherwise 0 |
| `revenue` | Simulated dollars paid for this one served impression |
| `reason` | filled, timeout, no_bid, or below_floor |

`publisher.datasets` stores generator parameters so a dataset cannot silently mix different sizes or random seeds.

## PostgreSQL

`daily_metrics` has one row per dataset/day/device/format/ad unit. It stores additive request, impression, revenue, and unfilled-reason totals. Its composite primary key makes transactional daily replacement idempotent.

`monetization_metrics` exposes the same columns with calculated fill rate and eCPM. Aggregating across rows must recompute ratios from summed numerators and denominators.

`pipeline_runs` stores the latest completed report for each dataset as JSONB with its completion timestamp. Failed runs do not replace the last successful report; raw data and daily marts may contain partial progress and can be rebuilt on restart.

## Generated report

- `summary`: weighted overall KPIs and failure counts.
- `segments`: additive device/format totals and derived metrics.
- `daily`: daily overall request, impression, revenue, and fill values.
- `forecast`: chronological boundaries, held-out predictions, MAPE, baseline MAPE, and next-day estimate.
- `simulation`: selected floor, training and holdout curves, eCPM/revenue changes, and two definitions of fill loss.
- `benchmark`: measured local ingestion/transform time, excluding dependency installation and model/report generation.

MAPE is the mean absolute relative error over positive daily actual fill rates, expressed as a percentage. The synthetic generator produces positive fill; a real-data adaptation must explicitly handle zero-fill days before computing MAPE.
