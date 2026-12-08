# Database connection pool exhaustion
keywords: database, db, connection, connections, pool, exhausted, exhaustion, postgres, 503

## Symptoms
- Requests fail with "connection pool exhausted" and 503/500 responses.
- Pool usage metrics sit at the maximum.

## Steps
1. Confirm saturation: check pool usage metrics and slow-query log for long-running transactions.
2. Kill or cancel queries running longer than 60s that hold connections.
3. Temporarily raise the pool size only if the database has spare connection headroom.
4. Roll back the most recent deploy if it introduced new queries or leaked connections.
5. Open a follow-up to add a statement timeout and pool-usage alerting.
