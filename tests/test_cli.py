import json
import subprocess
import sys
from pathlib import Path

import pytest
import respx

from stats_archiver import __version__
from stats_archiver.cli import main
from stats_archiver.github import API_URL

FIXTURES = Path(__file__).parent / "fixtures" / "github"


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


def test_run_reports_a_missing_setting(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://db.invalid/stats")
    monkeypatch.setenv("GH_TRAFFIC_REPOS", "octocat/hello-world")
    monkeypatch.delenv("GH_TRAFFIC_TOKEN", raising=False)

    assert main(["run"]) == 2
    assert "GH_TRAFFIC_TOKEN is not set" in capsys.readouterr().err


def test_run_archives_github_traffic(monkeypatch, capsys, schema_url):
    repo = "octocat/hello-world"
    monkeypatch.setenv("DATABASE_URL", schema_url)
    monkeypatch.setenv("GH_TRAFFIC_TOKEN", "token")
    monkeypatch.setenv("GH_TRAFFIC_REPOS", repo)
    assert main(["migrate"]) == 0

    with respx.mock(base_url=API_URL) as github_api:
        for endpoint in ("views", "clones", "popular/referrers", "popular/paths"):
            name = endpoint.removeprefix("popular/")
            sample = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
            github_api.get(f"/repos/{repo}/traffic/{endpoint}").respond(json=sample)

        assert main(["run"]) == 0

    assert "github: saved 34 rows from 1 repos" in capsys.readouterr().out


def test_runs_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "stats_archiver", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == f"stats-archiver {__version__}"
