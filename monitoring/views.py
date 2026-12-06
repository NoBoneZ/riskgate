import logging
import secrets

from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from kombu.exceptions import OperationalError
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from base.constants import DEFAULT_RULES
from monitoring.authentication import hash_api_key
from monitoring.models import ApiKey, BlocklistEntry, Partner, Rule, Transaction
from monitoring.scoring import hash_request, record_payment, score_inline
from monitoring.scoring_model import ModelUnavailable
from monitoring.serializers import (
    BlocklistEntrySerializer,
    ErrorSerializer,
    RuleSerializer,
    SandboxKeyRequestSerializer,
    SandboxKeySerializer,
    TransactionCreateSerializer,
    TransactionSerializer,
    UsageSerializer,
)
from monitoring.tasks import score_transaction

logger = logging.getLogger(__name__)


def health(request):
    return JsonResponse({"status": "ok"})


class SandboxKeyView(APIView):
    authentication_classes = []
    permission_classes = []
    throttle_classes = [AnonRateThrottle]

    @extend_schema(
        request=SandboxKeyRequestSerializer,
        responses={201: SandboxKeySerializer, 400: OpenApiResponse(description="Invalid fields")},
    )
    def post(self, request):
        serializer = SandboxKeyRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fields = serializer.validated_data
        raw_key = "vt_test_" + secrets.token_urlsafe(32)

        with transaction.atomic():
            partner = Partner.objects.create(
                name=fields["partner_name"],
                webhook_url=fields["webhook_url"],
                webhook_secret=secrets.token_urlsafe(32),
            )
            Rule.objects.bulk_create(
                Rule(partner=partner, code=code, action=action, params=params)
                for code, action, params in DEFAULT_RULES
            )
            ApiKey.objects.create(
                partner=partner, key_hash=hash_api_key(raw_key), plan=fields["plan"]
            )

        body = SandboxKeySerializer(
            {
                "partner_id": partner.id,
                "plan": fields["plan"],
                "api_key": raw_key,
                "webhook_secret": partner.webhook_secret,
            }
        ).data
        return Response(body, status=status.HTTP_201_CREATED)


class RuleListView(generics.ListAPIView):
    serializer_class = RuleSerializer
    # max 3 rows per partner
    pagination_class = None

    def get_queryset(self):
        return self.request.user.rules.order_by("code")


class RuleDetailView(generics.UpdateAPIView):
    serializer_class = RuleSerializer
    lookup_field = "code"
    http_method_names = ["patch"]

    def get_queryset(self):
        return self.request.user.rules.all()


class BlocklistView(generics.ListCreateAPIView):
    serializer_class = BlocklistEntrySerializer

    def get_queryset(self):
        return self.request.user.blocklist.order_by("account_number")

    def perform_create(self, serializer):
        serializer.instance, _ = BlocklistEntry.objects.get_or_create(
            partner=self.request.user, account_number=serializer.validated_data["account_number"]
        )


class BlocklistEntryView(generics.DestroyAPIView):
    serializer_class = BlocklistEntrySerializer
    lookup_field = "account_number"

    def get_queryset(self):
        return self.request.user.blocklist.all()


class TransactionCreateView(APIView):
    @extend_schema(
        request=TransactionCreateSerializer,
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                OpenApiTypes.STR,
                OpenApiParameter.HEADER,
                required=True,
                description="Unique per payment, 1 to 255 characters. A retry with the same key "
                "and body returns the original transaction.",
            )
        ],
        responses={
            201: TransactionSerializer,
            200: OpenApiResponse(TransactionSerializer, description="Replay of an earlier key"),
            400: OpenApiResponse(description="Missing Idempotency-Key or invalid fields"),
            401: ErrorSerializer,
            422: OpenApiResponse(ErrorSerializer, description="Key reused with a different body"),
            429: ErrorSerializer,
        },
    )
    def post(self, request):
        idempotency_key = request.headers.get("Idempotency-Key", "")
        if not 1 <= len(idempotency_key) <= 255:
            raise ValidationError({"Idempotency-Key": ["Send this header, 1 to 255 characters."]})
        serializer = TransactionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = serializer.validated_data
        request_hash = hash_request(payment)

        try:
            txn = record_payment(request.auth, payment, idempotency_key, request_hash)
        except IntegrityError:
            return replay(request.auth, idempotency_key, request_hash)

        try:
            txn = score_inline(txn, request.received_at)
        except ModelUnavailable:
            queue_scoring(txn)

        return Response(TransactionSerializer(txn).data, status=status.HTTP_201_CREATED)


def queue_scoring(txn):
    try:
        score_transaction.delay(str(txn.pk))
    except OperationalError:
        logger.warning("Could not queue scoring for transaction %s", txn.pk)


def replay(api_key, idempotency_key, request_hash):
    txn = Transaction.objects.prefetch_related("rule_hits").get(
        api_key=api_key, idempotency_key=idempotency_key
    )
    if txn.request_hash != request_hash:
        return Response(
            {"detail": "This Idempotency-Key was already used with a different request."},
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    return Response(TransactionSerializer(txn).data, headers={"Idempotent-Replayed": "true"})


class TransactionDetailView(generics.RetrieveAPIView):
    serializer_class = TransactionSerializer

    def get_queryset(self):
        return Transaction.objects.filter(api_key__partner=self.request.user).prefetch_related(
            "rule_hits"
        )


class UsageView(APIView):
    @extend_schema(responses={200: UsageSerializer, 401: ErrorSerializer})
    def get(self, request):
        month_start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        scored = request.auth.transactions.filter(created_at__gte=month_start).count()
        body = UsageSerializer(
            {
                "month": month_start.strftime("%Y-%m"),
                "plan": request.auth.plan,
                "transactions_scored": scored,
            }
        ).data
        return Response(body)
