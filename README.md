# Vantrace transaction monitoring API

A Django REST Framework service that scores payments for fraud and AML risk on behalf of partner fintechs. It answers within 150 ms from the partner's rules, asks the scoring model in the time left, and finishes the model's view in the background, delivering it by signed webhook.

## Run it

`docker compose up --build` starts Postgres, Redis, the unmodified mock model, the API on port 8010, a Celery worker, Celery beat and a demo webhook receiver. Then run `./scripts/smoke.sh` to create a key, score a payment, replay it, change a rule, block a receiver and read usage. Webhooks show up in `docker compose logs -f webhook-receiver`. The OpenAPI spec is `openapi.yaml`, also served with Swagger UI at http://localhost:8010/api/docs. Tests and lint run with `docker compose --profile test run --rm --build tests`.

A partner verifies a webhook by recomputing `HMAC-SHA256(secret, t + "." + raw body)` from the `Vantrace-Signature: t=...,v1=...` header, comparing with `hmac.compare_digest`, and rejecting timestamps older than five minutes. `Vantrace-Event-Id` stays the same across retries, so receivers can drop duplicates.

## Decisions and trade-offs

**The 150 ms answer comes from rules; the model is a bonus.** The mock never answers in under 100 ms, so only about 1 call in 15 fits the budget. The API runs the rules, then calls the model with whatever is left of 150 ms minus a 25 ms reserve. If the model answers, the final decision is the stricter of the two (approve, review, decline in that order), so the model can tighten a decision but never loosen one. If not, the rules decide alone and `model_status` is `pending`; a Celery task asks again with a 5 s timeout, retrying after 1, 2, 4 and 8 s, then marks it `unavailable`. The partner gets the settled result as a `transaction.scored` webhook. Measured over 200 requests against the real mock in Docker: median 133 ms, slowest 140 ms, about 6% scored inline.

**When the model cannot answer, the API fails open.** A payment no rule flags is approved. Sending 90% of traffic to review because a model is slow would stop partners' businesses, and the amount and blocklist rules still apply in real time. The cost is real: a fraudulent payment under ₦5M to an unlisted receiver gets through, and Nigerian instant transfers cannot be pulled back. Failing closed is a one-line change in `monitoring/decisions.py`.

**Rules are code, their settings are data.** Each rule type is a small function; each partner's thresholds, on/off switches and actions are rows changed through `PATCH /v1/rules/{code}`. Every fired rule stores a copy of the settings it ran with, so an old decision still explains itself after the rule changes. A new kind of rule needs code.

**Idempotency is a unique constraint.** `(api_key, idempotency_key)` is unique in Postgres. A replay with the same body returns the stored transaction as it is now (200, `Idempotent-Replayed: true`); a different body is 422. Two identical requests at once still produce one row, because the second insert waits for the first. Requests that fail validation are not stored, so the key can be reused.

**Velocity is serialised per sender.** A Postgres advisory lock per partner and sender stops two simultaneous payments from both counting the same earlier ones.

**Rate limits use a fixed one-minute window in Redis.** One `INCR` per request cannot race, unlike DRF's built-in throttles. It allows up to twice the limit across a minute boundary. If Redis is down the limiter lets requests through rather than take scoring down with it.

**Webhooks go through an outbox.** The event row is written in the same database transaction as the final decision and queued after commit. Retries back off from 30 s to 6 h, eight attempts over about 11 hours, with the schedule kept in Postgres and dispatched by beat, because long Celery countdowns on Redis can be delivered twice. Delivery is at least once.

**Usage counts rows.** `GET /v1/usage` counts the key's transactions this month, so it cannot drift from what was scored. Replays and rejected requests are not billed.

**Sync views.** DRF has no native async views, and 16 Gunicorn threads carry 600 requests a minute with room to spare.

## Assumptions

Sandbox key creation is open, limited to 10 a minute per IP, because the brief lets a partner create its own key. Amounts are naira and only NGN is accepted. Account numbers are 10-digit NUBANs. Velocity counts all of a partner's payments from the sender, declined ones included. The billing month runs on Lagos time. Rules and blocklists belong to the partner, not to a key. Migrations are not committed, so parallel model changes do not conflict; the Docker image runs `makemigrations` at build time, and a local checkout runs it before `migrate`.

## With more time

A token bucket rate limiter and `RateLimit` headers; a circuit breaker so a Redis outage costs one timeout rather than one per request (today such requests take 135 to 210 ms); a shadow mode for rules and storing rules that ran but did not fire; SSRF checks and HTTPS-only webhook URLs; secret rotation; a redeliver endpoint and alerts on failed webhooks; partitioning transactions by month.

## How AI was used

I used Claude to research how fraud APIs, idempotency keys and webhook signing work elsewhere, to plan the build, and to draft code and tests, which I reviewed until I could explain every line. I did not accept everything. I chose DRF over plain views and Django Ninja, and Celery over Django's Tasks framework. I turned down async views, bcrypt for API keys, DRF's built-in throttle, and retrying webhooks with long Celery countdowns, for the reasons above. Measuring the running stack, rather than trusting the tests, found two problems the drafts missed: the first broker publish in each process cost about 100 ms, and with Redis down each request spent 6 s reconnecting.