"""Authentication and inter-service trust primitives.

Two distinct trust models live here, intentionally separated:

  * Edge auth (browser/mobile client → api-gateway) uses asymmetric JWTs
    signed by user-service with an RS256 keyring. Verification happens at
    the gateway; downstream services trust the gateway's word.

  * Mesh auth (api-gateway → internal service) uses HMAC-signed identity
    headers. The asymmetric JWT does not flow past the gateway because
    every internal hop would otherwise need to fetch the JWKS, and that
    coupling is bad.

The split is a deliberate architectural decision: keep external trust
(JWT) at the edge, and propagate identity internally using a shape that
is fast to verify and operationally cheap.
"""
from __future__ import annotations
