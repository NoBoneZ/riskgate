from datetime import timedelta

from django.db import models


class Plan(models.TextChoices):
    STARTER = "starter"
    GROWTH = "growth"


class Decision(models.TextChoices):
    # order matters: least to most severe (see SEVERITY)
    APPROVE = "approve"
    REVIEW = "review"
    DECLINE = "decline"


class RuleCode(models.TextChoices):
    AMOUNT_OVER = "amount_over"
    SENDER_VELOCITY = "sender_velocity"
    BLOCKLISTED_RECEIVER = "blocklisted_receiver"


class ModelStatus(models.TextChoices):
    PENDING = "pending"
    SCORED = "scored"
    UNAVAILABLE = "unavailable"


class WebhookStatus(models.TextChoices):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"


PLAN_REQUESTS_PER_MINUTE = {Plan.STARTER: 60, Plan.GROWTH: 600}

SEVERITY = list(Decision)

# approve is just "no rule fired"
RULE_ACTIONS = [Decision.REVIEW, Decision.DECLINE]

# (code, action, params) seeded for every new partner
DEFAULT_RULES = [
    (RuleCode.AMOUNT_OVER, Decision.REVIEW, {"threshold": "5000000.00"}),
    (RuleCode.SENDER_VELOCITY, Decision.REVIEW, {"max_count": 5, "window_minutes": 10}),
    (RuleCode.BLOCKLISTED_RECEIVER, Decision.DECLINE, {}),
]

ACCOUNT_NUMBER = r"^\d{10}$"  # NUBAN

RESPONSE_BUDGET_SECONDS = 0.150
# headroom for saving the result and rendering the response
RESPONSE_RESERVE_SECONDS = 0.025

MODEL_TIMEOUT_SECONDS = 5
MODEL_MAX_RETRIES = 4
STALE_PENDING_AFTER = timedelta(seconds=60)

EVENT_TYPE = "transaction.scored"
RETRY_DELAYS = [
    timedelta(seconds=30),
    timedelta(minutes=2),
    timedelta(minutes=10),
    timedelta(minutes=30),
    timedelta(hours=1),
    timedelta(hours=3),
    timedelta(hours=6),
]
DISPATCH_LEASE = timedelta(seconds=60)
