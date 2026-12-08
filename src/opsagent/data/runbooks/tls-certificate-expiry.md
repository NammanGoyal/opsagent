# TLS certificate expiry
keywords: tls, ssl, certificate, cert, certs, expired, expiry, expires, https, handshake

## Symptoms
- Clients fail TLS handshakes; logs warn that a certificate expires soon.

## Steps
1. Check the certificate expiry date with `openssl s_client -connect host:443`.
2. Renew the certificate through the internal CA or ACME client.
3. Deploy the new certificate to the gateway and reload it without dropping connections.
4. Add an expiry alert at 21 and 7 days if one is missing.
