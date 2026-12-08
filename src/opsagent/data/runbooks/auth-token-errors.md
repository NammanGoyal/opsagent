# Token refresh and authentication errors
keywords: token, tokens, refresh, auth, authentication, login, jwt, jwks, invalid_grant, oauth

## Symptoms
- Users are logged out; `invalid_grant` errors on token refresh.

## Steps
1. Check whether refresh-token TTL or signing keys changed in the last deploy.
2. Verify the JWKS endpoint serves the current signing keys.
3. If keys rotated early, re-publish the previous key alongside the new one.
4. Communicate to support that affected users need to log in again.
