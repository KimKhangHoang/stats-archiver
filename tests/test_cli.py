import subprocess
import sys

import pytest

from stats_archiver import __version__
from stats_archiver.cli import main


def test_no_arguments_prints_help(capsys):
    assert main([]) == 0
    assert "usage: stats-archiver" in capsys.readouterr().out


def test_version_flag_prints_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"stats-archiver {__version__}"


def test_migrate_needs_a_database_url(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert main(["migrate"]) == 2
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_migrate_applies_migrations_then_reports_up_to_date(monkeypatch, capsys, schema_url):
    monkeypatch.setenv("DATABASE_URL", schema_url)

    assert main(["migrate"]) == 0
    assert "applied 0001_initial_schema" in capsys.readouterr().out

    assert main(["migrate"]) == 0
    assert "database is already up to date" in capsys.readouterr().out


def test_runs_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "stats_archiver", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == f"stats-archiver {__version__}"
