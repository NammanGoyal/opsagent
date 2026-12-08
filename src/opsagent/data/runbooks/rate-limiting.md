# Third-party rate limiting
keywords: rate, limit, limiting, 429, throttling, throttled, provider, sms, quota

## Symptoms
- Upstream provider returns HTTP 429; retry queues grow.

## Steps
1. Confirm the 429 rate and which provider account is throttled.
2. Reduce send concurrency and make sure retries use exponential backoff with jitter.
3. Fail over to the secondary provider if one is configured.
4. Ask the provider for a quota increase if the traffic is expected.
