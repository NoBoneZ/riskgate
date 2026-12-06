from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from base.constants import RuleCode
from monitoring.models import RuleHit, Transaction


def amount_over(partner, payment, params):
    return payment["amount"] > Decimal(params["threshold"])


def sender_velocity(partner, payment, params):
    since = timezone.now() - timedelta(minutes=params["window_minutes"])
    earlier = Transaction.objects.filter(
        api_key__partner=partner,
        sender_account=payment["sender_account"],
        created_at__gte=since,
    ).count()
    return earlier + 1 > params["max_count"]


def blocklisted_receiver(partner, payment, params):
    return partner.blocklist.filter(account_number=payment["receiver_account"]).exists()


RULE_CHECKS = {
    RuleCode.AMOUNT_OVER: amount_over,
    RuleCode.SENDER_VELOCITY: sender_velocity,
    RuleCode.BLOCKLISTED_RECEIVER: blocklisted_receiver,
}


def evaluate_rules(partner, payment):
    return [
        RuleHit(rule_code=rule.code, action=rule.action, params=rule.params)
        for rule in partner.rules.filter(enabled=True)
        if RULE_CHECKS[rule.code](partner, payment, rule.params)
    ]
