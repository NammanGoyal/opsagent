# High API latency
keywords: latency, slow, slowness, p99, p95, response, index, indexer, lag

## Symptoms
- p99 latency above SLO; timeouts in downstream callers.

## Steps
1. Identify the slow endpoint from the latency dashboard.
2. Check recent schema migrations for missing indexes and run EXPLAIN on the slow query.
3. Check upstream dependencies for latency and enable cached fallbacks where available.
4. Scale out the service if CPU is saturated.
