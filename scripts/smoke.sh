#!/usr/bin/env sh
# end-to-end demo against `docker compose up`. needs curl + python3
set -eu

BASE="${BASE:-http://localhost:8010}"
field() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)"; }
step() { printf '\n== %s\n' "$1"; }

step "Create a sandbox key (webhooks go to the demo receiver)"
KEY=$(curl -sf -X POST "$BASE/v1/sandbox/keys" -H 'Content-Type: application/json' \
  -d '{"partner_name":"Smoke Pay","plan":"starter","webhook_url":"http://partner.test:9000/"}' \
  | field '["api_key"]')
AUTH="Authorization: Bearer $KEY"
echo "api_key=$KEY"

PAYMENT='{"amount":"250000.00","currency":"NGN","sender_account":"0123456789","receiver_account":"9876543210"}'
IDEM="smoke-$(date +%s)"

step "Score a payment"
curl -s -i -X POST "$BASE/v1/transactions" -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $IDEM" -d "$PAYMENT"

step "Replay it with the same Idempotency-Key (200, Idempotent-Replayed: true)"
curl -s -i -X POST "$BASE/v1/transactions" -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $IDEM" -d "$PAYMENT"

step "Lower the amount threshold to 100000, then score again (review, amount_over fires)"
curl -s -X PATCH "$BASE/v1/rules/amount_over" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"params":{"threshold":"100000.00"}}'
echo
curl -s -X POST "$BASE/v1/transactions" -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $IDEM-2" -d "$PAYMENT"

step "Block the receiver, then score again (decline)"
curl -s -X POST "$BASE/v1/blocklist" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"account_number":"9876543210"}'
echo
curl -s -X POST "$BASE/v1/transactions" -H "$AUTH" -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $IDEM-3" -d "$PAYMENT"

step "Usage this month"
curl -s "$BASE/v1/usage" -H "$AUTH"
printf '\n\nWebhooks: docker compose logs -f webhook-receiver\n'
