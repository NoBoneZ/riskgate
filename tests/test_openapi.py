from io import StringIO
from pathlib import Path

import yaml
from django.core.management import call_command

SPEC = Path(__file__).resolve().parent.parent / "openapi.yaml"


def generate_spec():
    out = StringIO()
    call_command("spectacular", "--validate", "--fail-on-warn", stdout=out)
    return out.getvalue()


def test_committed_spec_matches_the_code():
    # If this fails, regenerate with: python manage.py spectacular --file openapi.yaml
    assert generate_spec() == SPEC.read_text()


def test_spec_documents_every_v1_endpoint():
    paths = yaml.safe_load(SPEC.read_text())["paths"]

    assert set(paths) == {
        "/v1/sandbox/keys",
        "/v1/transactions",
        "/v1/transactions/{id}",
        "/v1/rules",
        "/v1/rules/{code}",
        "/v1/blocklist",
        "/v1/blocklist/{account_number}",
        "/v1/usage",
    }
    assert set(paths["/v1/transactions"]) == {"post"}
    assert set(paths["/v1/rules/{code}"]) == {"patch"}
    assert "security" not in paths["/v1/sandbox/keys"]["post"]
