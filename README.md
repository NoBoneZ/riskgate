# Vantrace transaction monitoring API

A Django REST Framework service that scores payments for fraud and AML risk on behalf of partner fintechs. It answers within 150 ms from the partner's rules, asks the scoring model in the time left, and finishes the model's view in the background, delivering it by signed webhook.

## Run it

`docker compose up --build` starts Postgres, Redis, the unmodified mock model, the API on port 8010, a Celery worker and beat, and a demo webhook receiver. `./scripts/smoke.sh` walks through key creation, scoring, replay, a rule change, the blocklist and usage; webhooks show in `docker compose logs -f webhook-receiver`. Spec: `openapi.yaml`, or Swagger UI at http://localhost:8010/api/docs. Tests and lint: `docker compose --profile test run --rm --build tests`.

Partners verify webhooks by recomputing `HMAC-SHA256(secret, t + "." + raw body)` from `Vantrace-Signature: t=...,v1=...` and rejecting timestamps older than 5 minutes. `Vantrace-Event-Id` is stable across retries for dedup.

## Decisions and trade-offs

- **Rules answer, the model is extra:** rules run first, the model gets what's left of 150 ms (minus a 25 ms reserve), and the stricter decision wins, so the model can tighten but never loosen (median 133 ms, max 140 ms after warm-up, ~6% scored inline).
- **Slow model:** the rules decide, `model_status` is `pending`, and a Celery task retries the model (1, 2, 4, 8 s) and sends the settled result as a `transaction.scored` webhook.
- **Fail open:** with no model answer, a payment no rule flags is approved, so fraud under ₦5M to an unlisted receiver gets through; failing closed is one line in `monitoring/decisions.py`.
- **Rule settings are data:** per-partner rows changed with `PATCH /v1/rules/{code}`, and each fired rule stores the settings it ran with so old decisions stay explainable.
- **Idempotency:** a unique `(api_key, idempotency_key)`; a same-body replay returns the original (200, `Idempotent-Replayed: true`) and a different body gets 422.
- **Velocity:** a Postgres advisory lock per partner and sender stops two simultaneous payments from missing each other.
- **Rate limits:** a fixed one-minute Redis window (up to 2x across a minute boundary) that fails open if Redis is down.
- **Webhooks:** an outbox written with the decision, retried 30 s to 6 h (8 attempts), with a row lock during delivery so no event is sent twice.
- **Usage:** counts the key's transactions this month, so replays and rejected requests aren't billed.
- **Model errors:** any non-2xx, timeout or bad answer counts as "no answer"; the timeout is per connect/read step, not a total deadline.

## Assumptions

Key creation is open (10 a minute per IP). NGN only; accounts are 10-digit NUBANs. Velocity counts all of a partner's payments from the sender, declined ones included. Billing months run on Lagos time. Rules and blocklists belong to the partner, not the key.

## With more time

A total deadline on the model call; a token bucket and `RateLimit` headers; a Redis circuit breaker; a shadow mode for rules and storing rules that ran but did not fire; SSRF checks and HTTPS-only webhook URLs; secret rotation; a redeliver endpoint and alerts on failed webhooks; partitioning transactions by month.

## How AI was used

I used Claude for research, first drafts of the code and tests, and a final check in Docker. I read everything before keeping it, and the full log is in `notes/ai-usage.md`.

I turned down async views (DRF has no native support, and sync threads are enough here), bcrypt for API keys (a SHA-256 lookup is enough for long random keys), DRF's built-in throttle (it can race), and long Celery countdowns for webhook retries (Redis can deliver them twice). I had kept migrations out of git to avoid merge conflicts; a review showed a model change breaking in Docker, so I committed them.
