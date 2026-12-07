# Vantrace transaction monitoring API

A Django REST Framework service that scores payments for fraud and AML risk on behalf of partner fintechs. It answers within 150 ms from the partner's rules, asks the scoring model in the time left, and finishes the model's view in the background, delivering it by signed webhook.

## Run it

`docker compose up --build` starts Postgres, Redis, the unmodified mock model, the API on port 8010, a Celery worker and beat, and a demo webhook receiver. `./scripts/smoke.sh` walks through key creation, scoring, replay, a rule change, the blocklist and usage; webhooks show in `docker compose logs -f webhook-receiver`. Spec: `openapi.yaml`, or Swagger UI at http://localhost:8010/api/docs. Tests and lint: `docker compose --profile test run --rm --build tests`.

Partners verify webhooks by recomputing `HMAC-SHA256(secret, t + "." + raw body)` from `Vantrace-Signature: t=...,v1=...` and rejecting timestamps older than 5 minutes. `Vantrace-Event-Id` is stable across retries for dedup.

## Decisions and trade-offs

- **Rules answer, the model is extra.** The rules run first, then the model gets whatever is left of 150 ms (minus 25 ms reserve); if it answers, the stricter decision wins, so it can tighten but never loosen. If not, the rules decide, `model_status` is `pending`, and a Celery task retries the model (1, 2, 4, 8 s) and sends the settled result as a `transaction.scored` webhook (measured in Docker: median 133 ms, max 140 ms, ~6% scored inline).
- **Fail open.** With no model answer, a payment no rule flags is approved, because sending most traffic to review would stall partners. The cost is fraud under ₦5M to an unlisted receiver getting through; failing closed is one line in `monitoring/decisions.py`.
- **Rule settings are data.** Thresholds, switches and actions are per-partner rows changed with `PATCH /v1/rules/{code}`. Each fired rule stores the settings it ran with, so old decisions stay explainable; a new kind of rule needs code.
- **Idempotency is a unique constraint** on `(api_key, idempotency_key)`. A same-body replay returns the stored transaction (200, `Idempotent-Replayed: true`), a different body is 422, and concurrent duplicates still make one row.
- **Velocity** takes a Postgres advisory lock per partner and sender, so two simultaneous payments can't both miss each other.
- **Rate limits** are a fixed one-minute window with one Redis `INCR`, which can let up to 2x through across a minute boundary. If Redis is down, scoring and key creation fail open.
- **Webhooks go through an outbox** written in the same transaction as the decision, retried from 30 s to 6 h (8 attempts) on a schedule kept in Postgres. Delivery holds a row lock during the HTTP call so two workers can't send the same event; the cost is a DB connection per slow partner.
- **Usage counts rows** for the key this month, so it can't drift from what was scored; replays and rejected requests aren't billed.
- **Model errors**: any non-2xx, timeout or malformed answer counts as "no answer". The timeout is per connect/read step rather than a total deadline, fine for this mock but not for a model that trickles bytes.

## Assumptions

Sandbox key creation is open, limited to 10 a minute per IP, because the brief lets a partner create its own key. Amounts are naira and only NGN is accepted. Account numbers are 10-digit NUBANs. Velocity counts all of a partner's payments from the sender, declined ones included. The billing month runs on Lagos time. Rules and blocklists belong to the partner, not to a key.

## With more time

A total deadline on the model call; a token bucket and `RateLimit` headers; a Redis circuit breaker; a shadow mode for rules and storing rules that ran but did not fire; SSRF checks and HTTPS-only webhook URLs; secret rotation; a redeliver endpoint and alerts on failed webhooks; partitioning transactions by month.

## How AI was used

I used Claude to research idempotency and webhook signing, draft most of the code and tests, and check the finished repo against the brief in Docker. I read everything before keeping it.

I turned down async views (DRF has no native support, and sync threads are enough here), bcrypt for API keys (a SHA-256 lookup is enough for random keys), DRF's built-in throttle (it can race), and long Celery countdowns for webhook retries (they can be delivered twice on Redis).

Timing the running stack, not the tests, showed the first Celery publish per worker cost ~100 ms and a Redis outage hung each request for 6 s. A review afterwards found a model 4xx turning into a 500 and my `.env` ending up in the image. I had also kept migrations out of git to avoid merge conflicts; the review talked me out of that.
