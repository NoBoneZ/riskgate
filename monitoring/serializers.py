from decimal import Decimal

from rest_framework import serializers

from base.constants import ACCOUNT_NUMBER, RULE_ACTIONS, Decision, Plan, RuleCode
from monitoring.models import BlocklistEntry, Rule, RuleHit, Transaction


class SandboxKeyRequestSerializer(serializers.Serializer):
    partner_name = serializers.CharField(max_length=200)
    plan = serializers.ChoiceField(choices=Plan.choices)
    webhook_url = serializers.URLField()


class SandboxKeySerializer(serializers.Serializer):
    partner_id = serializers.IntegerField()
    plan = serializers.ChoiceField(choices=Plan.choices)
    api_key = serializers.CharField(
        help_text="Shown once. Send it as `Authorization: Bearer <key>`."
    )
    webhook_secret = serializers.CharField(help_text="Shown once. Verifies webhook signatures.")


class AmountOverParamsSerializer(serializers.Serializer):
    threshold = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)


class SenderVelocityParamsSerializer(serializers.Serializer):
    max_count = serializers.IntegerField(min_value=1)
    window_minutes = serializers.IntegerField(min_value=1, max_value=24 * 60)


class BlocklistedReceiverParamsSerializer(serializers.Serializer):
    pass


RULE_PARAMS_SERIALIZERS = {
    RuleCode.AMOUNT_OVER: AmountOverParamsSerializer,
    RuleCode.SENDER_VELOCITY: SenderVelocityParamsSerializer,
    RuleCode.BLOCKLISTED_RECEIVER: BlocklistedReceiverParamsSerializer,
}


class RuleSerializer(serializers.ModelSerializer):
    action = serializers.ChoiceField(choices=RULE_ACTIONS)

    class Meta:
        model = Rule
        fields = ["code", "enabled", "action", "params", "updated_at"]
        read_only_fields = ["code", "updated_at"]

    def validate_params(self, value):
        params = RULE_PARAMS_SERIALIZERS[self.instance.code](data=value)
        params.is_valid(raise_exception=True)
        # .data, not .validated_data: JSONField can't store Decimal
        return params.data


class BlocklistEntrySerializer(serializers.ModelSerializer):
    account_number = serializers.RegexField(ACCOUNT_NUMBER)

    class Meta:
        model = BlocklistEntry
        fields = ["account_number", "created_at"]


class TransactionCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    # thresholds are naira, no FX for now
    currency = serializers.ChoiceField(choices=["NGN"])
    sender_account = serializers.RegexField(ACCOUNT_NUMBER)
    receiver_account = serializers.RegexField(ACCOUNT_NUMBER)


class RuleHitSerializer(serializers.ModelSerializer):
    class Meta:
        model = RuleHit
        fields = ["rule_code", "action", "params"]


class TransactionSerializer(serializers.ModelSerializer):
    # also the webhook payload

    decision = serializers.ChoiceField(
        source="final_decision", choices=Decision.choices, read_only=True
    )
    decision_basis = serializers.ChoiceField(choices=["rules", "rules_and_model"], read_only=True)
    rule_hits = RuleHitSerializer(many=True, read_only=True)

    class Meta:
        model = Transaction
        fields = [
            "id",
            "decision",
            "decision_basis",
            "rules_decision",
            "rule_hits",
            "model_status",
            "model_score",
            "model_decision",
            "model_version",
            "amount",
            "currency",
            "sender_account",
            "receiver_account",
            "created_at",
        ]


class UsageSerializer(serializers.Serializer):
    month = serializers.CharField(help_text="Calendar month in Lagos time, as YYYY-MM.")
    plan = serializers.ChoiceField(choices=Plan.choices)
    transactions_scored = serializers.IntegerField()


class ErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()
