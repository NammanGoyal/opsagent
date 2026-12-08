# Rolling back a bad deploy
keywords: deploy, deployment, rollback, roll, back, release, regression, version, revert

## Symptoms
- Error rate or latency jumps right after a release.

## Steps
1. Compare the error-rate graph with the deploy timeline to confirm correlation.
2. Freeze further deploys for the affected service.
3. Roll back to the previous release with the deploy tool and watch error rates for 10 minutes.
4. Record the bad version in the incident ticket and open a bug for the regression.
