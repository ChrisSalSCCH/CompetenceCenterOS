"""Hermetic unit tests for the first-run configuration (no database, no network)."""

import pytest
from services.bootstrap import BootstrapConfigError, read_config, slugify

GOOD_PASSWORD = "correct-horse-battery"  # noqa: S105 - test value


def test_no_variables_means_no_bootstrap():
    assert read_config({}) is None


def test_valid_configuration_uses_defaults():
    cfg = read_config({"BOOTSTRAP_ADMIN_EMAIL": " Admin@Example.org ", "BOOTSTRAP_ADMIN_PASSWORD": GOOD_PASSWORD})
    assert cfg is not None
    assert cfg.email == "admin@example.org"
    assert cfg.org_name == "My organization"
    assert cfg.admin_name == "Administrator"
    assert cfg.governance_mode == "consent"


def test_password_can_come_from_a_mounted_secret(tmp_path):
    secret = tmp_path / "admin_password"
    secret.write_text(GOOD_PASSWORD + "\n", encoding="utf-8")
    cfg = read_config({"BOOTSTRAP_ADMIN_EMAIL": "a@b.example", "BOOTSTRAP_ADMIN_PASSWORD_FILE": str(secret)})
    assert cfg is not None
    assert cfg.password == GOOD_PASSWORD


@pytest.mark.parametrize(
    "env",
    [
        {"BOOTSTRAP_ADMIN_PASSWORD": GOOD_PASSWORD},
        {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.org"},
        {"BOOTSTRAP_ADMIN_EMAIL": "not-an-email", "BOOTSTRAP_ADMIN_PASSWORD": GOOD_PASSWORD},
        {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.org", "BOOTSTRAP_ADMIN_PASSWORD": "short"},
        {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.org", "BOOTSTRAP_ADMIN_PASSWORD": "x" * 129},
        {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.org", "BOOTSTRAP_ADMIN_PASSWORD": GOOD_PASSWORD, "BOOTSTRAP_GOVERNANCE_MODE": "anarchy"},
        {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.org", "BOOTSTRAP_ADMIN_PASSWORD": GOOD_PASSWORD, "BOOTSTRAP_ORG_NAME": "o" * 121},
        {"BOOTSTRAP_ADMIN_EMAIL": "admin@example.org", "BOOTSTRAP_ADMIN_PASSWORD_FILE": "/nonexistent/secret"},
    ],
)
def test_incomplete_or_invalid_configuration_stops_startup(env):
    with pytest.raises(BootstrapConfigError):
        read_config(env)


def test_slug_is_url_safe_and_bounded():
    assert slugify("SCCH – Kernel & Co.") == "scch-kernel-co"
    assert slugify("–––") == "organization"
    assert len(slugify("a" * 200)) <= 60
