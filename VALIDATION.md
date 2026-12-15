# Local validation — December 15, 2026

The complete `demo-v1` run ingested and transformed 270,000 synthetic requests across 90 days using real MongoDB and PostgreSQL containers.

| Measurement | Observed result |
| --- | --- |
| Requests | 270,000 |
| Served impressions | 212,945 |
| Fill rate | 78.87% |
| eCPM | $2.04 |
| Synthetic revenue | $435.46 |
| CTV timeout share of all unfilled requests | 31.59% |
| Held-out forecast MAPE | 0.86% |
| Lag-seven baseline MAPE | 1.11% |
| Training-selected video floor | $1.00 CPM |
| Holdout eCPM / revenue lift | 0% / 0% |
| Relative fill loss | 0% |
| Ingestion + transformation duration | 405.7 seconds |
| Local throughput during this run | 665.5 events/second |

Hardware was shared with other running Docker services. These are local observations, not an AWS capacity benchmark. Neither 5M events/day on AWS nor the proposed 12% eCPM improvement has been demonstrated. The generated data did not support raising the floor under the 2% fill-loss constraint.

Raw reports are generated in `reports/`. Replaying the first day twice was verified to preserve request, impression, and revenue totals.

Final verification: six pytest tests passed and two Playwright browser tests passed. Browser checks exercised live database results, plotted forecasts, price-slider updates, executive-summary download, and mobile viewport fit. The browser assertion timeout is 15 seconds to accommodate local database latency under shared resource load. Pytest emitted a non-failing pandas deprecation warning for `dayofweek`.
