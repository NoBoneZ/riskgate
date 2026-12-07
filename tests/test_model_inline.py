import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from monitoring.models import Transaction
from tests.conftest import MODEL_URL, model_answers, post_payment


@pytest.mark.django_db
def test_quick_model_answer_is_part_of_the_response(client, http):
    model_answers(http, decision="decline", risk_score=0.91)

    body = post_payment(client, "key-1").json()

    assert body["decision"] == "decline"
    assert body["decision_basis"] == "rules_and_model"
    assert body["model_status"] == "scored"
    assert body["model_score"] == 0.91
    assert body["model_version"] == "v1.3.0"
    assert body["rules_decision"] == "approve"


@pytest.mark.django_db
def test_model_cannot_soften_a_rule_decision(client, http):
    model_answers(http, decision="approve")

    body = post_payment(client, "key-1", amount="6000000.00").json()

    assert body["rules_decision"] == "review"
    assert body["decision"] == "review"


@pytest.mark.django_db
def test_model_can_make_a_rule_decision_stricter(client, http):
    model_answers(http, decision="decline", risk_score=0.95)

    body = post_payment(client, "key-1", amount="6000000.00").json()

    assert body["decision"] == "decline"


@pytest.mark.django_db
@pytest.mark.parametrize("status", [500, 400])
def test_model_error_falls_back_to_rules_and_stays_pending(client, http, status):
    http.post(MODEL_URL, status=status, json={"error": "nope"})

    response = post_payment(client, "key-1")

    assert response.status_code == 201
    body = response.json()
    assert body["decision"] == "approve"
    assert body["decision_basis"] == "rules"
    assert body["model_status"] == "pending"
    assert body["model_score"] is None


@pytest.mark.django_db
def test_bad_model_decision_ignored(client, http):
    http.post(MODEL_URL, json={"risk_score": 0.5, "decision": "maybe", "model_version": "v9"})

    body = post_payment(client, "key-1").json()

    assert body["model_status"] == "pending"
    assert body["model_decision"] is None


@pytest.mark.django_db
def test_response_reports_its_own_duration(client):
    response = post_payment(client, "key-1")

    assert response["Server-Timing"].startswith("app;dur=")


class SlowModel(BaseHTTPRequestHandler):
    def do_POST(self):
        time.sleep(2)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def slow_model(settings, http):
    # real socket: the mock answers instantly, so it can't exercise the timeout
    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowModel)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    http.add_passthru(url)
    settings.SCORING_MODEL_URL = url
    yield
    server.shutdown()


@pytest.mark.django_db
def test_slow_model_does_not_hold_the_response_past_150ms(client, slow_model):
    post_payment(client, "warm-up")  # first request pays one-off costs such as imports

    started = time.monotonic()
    response = post_payment(client, "key-1")
    elapsed = time.monotonic() - started

    assert response.status_code == 201
    assert elapsed < 0.150
    assert response.json()["model_status"] == "pending"
    assert Transaction.objects.get(pk=response.json()["id"]).final_decision == "approve"
