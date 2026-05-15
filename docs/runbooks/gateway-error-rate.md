# Runbook: api-gateway 5xx error rate alert

The Prometheus alert `GatewayHighErrorRateFastBurn` is firing.

## What it means

`api-gateway 5xx > 5% over the last 5 minutes`. The gateway is returning
service unavailable (503), gateway timeout (504), or bad gateway (502)
to a meaningful slice of traffic.

## Triage in 60 seconds

```bash
# Which upstreams are failing?
sum by (route) (rate(platform_http_requests_total{service="api-gateway",status_class="5xx"}[5m]))

# Is the breaker open for an upstream?
sum by (target, to_state) (
  increase(platform_breaker_transitions_total{service="api-gateway"}[10m])
)

# Latency look healthy?
histogram_quantile(0.99,
  sum by (le, route) (
    rate(platform_http_request_duration_seconds_bucket{service="api-gateway"}[5m])
  )
)
```

## Most common causes

| Symptom | Likely cause | First action |
|---|---|---|
| 503s, breaker OPEN for `user-service` | user-service crashed or partitioned | `kubectl get pods -n platform -l app.kubernetes.io/name=user-service` and check restarts |
| 503s, breaker OPEN for `task-service` | task-service or its Postgres degraded | Same as above; also check Postgres metrics in Azure |
| 503s, "upstream saturated" | bulkhead full — a slow upstream backing up | The narration in the chaos-theater's `slow_network` matches this exactly. Most likely a noisy neighbour or a runaway request. |
| 504s, no breaker open | upstream is slow, not failing | Check the upstream's own `platform_http_request_duration_seconds` |
| 401s spike (not actually 5xx) | JWT keyring rotated, gateway hasn't refreshed JWKS yet | `kubectl rollout restart deploy/api-gateway -n platform` |
| 502s, all upstreams | gateway can't reach in-cluster DNS | check CoreDNS pods; the `dns_failure` scenario walks this |

## Mitigations

If the upstream is genuinely down, the breaker is already protecting the
gateway — fast-failing is better than backing up the queue. Focus on
restoring the upstream, not on disabling the breaker.

If the breaker is OPEN against a healthy upstream (false positive), the
threshold may be too tight; raise `breaker_threshold` in the gateway's
`UpstreamConfig` for that target and ship a new release.

## Escalation

If the 5xx rate stays above 5% for more than 15 minutes despite the
above, page the on-call. The corresponding scenario in the chaos-theater
is usually `cascading_failure` — multiple upstream breakers tripping in
sequence.
