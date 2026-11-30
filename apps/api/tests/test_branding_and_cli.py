from pathlib import Path

import pytest

from adjudicator import branding, cli
from adjudicator.config import Settings


def test_every_themed_term_has_a_plain_label() -> None:
    expected = {
        "Ledger",
        "Docket",
        "Ruling",
        "Writ",
        "Excommunicado",
        "Campaign",
        "Excommunication",
    }
    assert set(branding.THEMED_TERMS) == expected
    assert all(label.strip() for label in branding.THEMED_TERMS.values())
    assert branding.themed("Ruling") == "Ruling (attestation)"


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["version"]) == 0
    assert branding.PRODUCT_NAME in capsys.readouterr().out


def test_cli_demo_seed_is_dry_run_by_default(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["demo", "seed"]) == 0
    assert "dry run" in capsys.readouterr().out


def test_serve_defaults_to_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADJ_HOST", raising=False)
    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert settings.ai_provider == "disabled"


def test_default_database_is_local_sqlite_in_data_dir(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path, database_url="")
    assert settings.resolved_database_url().startswith("sqlite+pysqlite:///")
    assert settings.resolved_database_url().endswith("/adjudicator.sqlite3")
