# Runbook: task-service payment replay queue is growing

The Prometheus alert `PaymentQueueDepthGrowing` is firing.

## What it means

task-service's `PaymentGateway` queues charges when the payment-provider
breaker is OPEN or when the provider returns an HTTP error. A background
loop (`replay_loop`) drains the queue every 5 seconds. When the queue is
growing faster than it's draining for >5 minutes, either the provider is
sustained-down or our replay logic has a bug.

## Triage

```bash
# Queue depth, by pod
sum by (pod) (payment_replay_queue_depth)

# Provider success / failure
sum(rate(platform_http_requests_total{service="task-service",route="/projects/charge",status_class="2xx"}[5m]))
sum(rate(platform_http_requests_total{service="task-service",route="/projects/charge",status_class="5xx"}[5m]))

# Breaker state for the payment target
platform_breaker_transitions_total{service="task-service",target="payments"}
```

Curl the provider directly from a debug pod:

```bash
kubectl run debug --rm -it --image=curlimages/curl -n platform -- \
  curl -v https://api.stripe.com/v1/charges
```

## Most common causes

| Symptom | Likely cause | First action |
|---|---|---|
| Provider HTTP 5xx | provider outage (matches `third_party_outage` scenario) | Do nothing — replay loop drains automatically when provider returns. Monitor. |
| Provider HTTP 429 | we're getting rate-limited | Back off charge volume; the replay loop will retry. |
| Provider HTTP 4xx (not 429) | We're sending malformed requests | Inspect `task-service` logs for the recent failure; queue won't drain until we fix the call shape |
| Breaker OPEN but provider healthy | network egress NetworkPolicy is rejecting the request | Check the policy in `infra/helm/task-service/values.yaml` |

## Idempotency keys

Every queued charge has an idempotency key (`idempotency_key` in the body).
If the same key was sent before, the provider de-dupes; we also have an
in-memory `_seen` set in `PaymentGateway` that returns `status=duplicate`
without calling out. **Never** generate a fresh idempotency key when
replaying a queued charge.

## Manual drain

If the provider is back and the loop seems stuck:

```bash
# Restart task-service so the loop starts fresh. The replay queue is
# in-memory only, so a restart loses queued items — only do this if you
# know they were going to fail forever.
kubectl rollout restart deploy/task-service -n platform
```

## Followup

A `task-service` Postgres-backed replay queue is on the backlog. The
in-memory queue is a known trade-off — it survives pod restarts via the
replay loop on the same pod but not pod replacement. If this alert fires
often enough to be annoying, that's the signal to do the migration.
