import json
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
import respx

from stats_archiver import __version__
from stats_archiver.cli import main
from stats_archiver.github import API_URL as GITHUB_API_URL

FIXTURES = Path(__file__).parent / "fixtures"


def sample(source: str, name: str):
    return json.loads((FIXTURES / source / f"{name}.json").read_text(encoding="utf-8"))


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


def test_run_reports_a_missing_goatcounter_token(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://db.invalid/stats")
    monkeypatch.setenv("GH_TRAFFIC_TOKEN", "token")
    monkeypatch.setenv("GH_TRAFFIC_REPOS", "octocat/hello-world")
    monkeypatch.setenv("GOATCOUNTER_SITES", "mysite")
    monkeypatch.delenv("GOATCOUNTER_TOKEN_MYSITE", raising=False)

    assert main(["run"]) == 2
    assert "GOATCOUNTER_TOKEN_MYSITE is not set" in capsys.readouterr().err


REPO = "octocat/hello-world"
GOATCOUNTER_HITS_URL = "https://mysite.goatcounter.com/api/v0/stats/hits"


def prepare_run(monkeypatch, schema_url: str) -> None:
    """Point the run command at an empty schema and fake settings, then create the tables."""
    monkeypatch.setenv("DATABASE_URL", schema_url)
    monkeypatch.setenv("GH_TRAFFIC_TOKEN", "token")
    monkeypatch.setenv("GH_TRAFFIC_REPOS", REPO)
    monkeypatch.setenv("GOATCOUNTER_SITES", "mysite")
    monkeypatch.setenv("GOATCOUNTER_TOKEN_MYSITE", "token")
    assert main(["migrate"]) == 0


def mock_github(api: respx.MockRouter) -> None:
    for endpoint in ("views", "clones", "popular/referrers", "popular/paths"):
        name = endpoint.removeprefix("popular/")
        api.get(f"{GITHUB_API_URL}/repos/{REPO}/traffic/{endpoint}").respond(
            json=sample("github", name)
        )


def log_lines(stderr: str) -> list[dict]:
    return [json.loads(line) for line in stderr.splitlines()]


def recorded_runs(schema_url: str) -> list[tuple]:
    with psycopg.connect(schema_url) as conn:
        query = "select run_id, source, status, rows_written, error from runs order by id"
        return conn.execute(query).fetchall()


def test_run_archives_every_source(monkeypatch, capsys, schema_url):
    prepare_run(monkeypatch, schema_url)
    capsys.readouterr()

    with respx.mock() as api:
        mock_github(api)
        api.get(GOATCOUNTER_HITS_URL).respond(json=sample("goatcounter", "stats_hits"))

        assert main(["run"]) == 0

    logs = log_lines(capsys.readouterr().err)
    finished = {
        line["source"]: line["rows_written"] for line in logs if line["event"] == "source finished"
    }
    assert finished == {"github": 34, "goatcounter": 6}
    # Every line of the run carries the same run ID, and so does each row in the runs table.
    run_ids = {line["run_id"] for line in logs}
    assert len(run_ids) == 1

    runs = recorded_runs(schema_url)
    assert [(source, status, rows) for _, source, status, rows, _ in runs] == [
        ("github", "succeeded", 34),
        ("goatcounter", "succeeded", 6),
    ]
    assert {str(run_id) for run_id, *_ in runs} == run_ids


def test_a_failing_source_does_not_stop_the_other(monkeypatch, capsys, schema_url):
    prepare_run(monkeypatch, schema_url)
    capsys.readouterr()

    with respx.mock() as api:
        mock_github(api)
        api.get(GOATCOUNTER_HITS_URL).respond(401, json={"error": "unknown token"})

        assert main(["run"]) == 1

    runs = [(source, status, rows) for _, source, status, rows, _ in recorded_runs(schema_url)]
    assert runs == [("github", "succeeded", 34), ("goatcounter", "failed", 0)]

    logs = log_lines(capsys.readouterr().err)
    [failed] = [line for line in logs if line["event"] == "source failed"]
    assert failed["source"] == "goatcounter"
    assert "unknown token" in failed["error"]
    assert logs[-1]["event"] == "run finished"
    assert logs[-1]["failed_sources"] == 1


def test_runs_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "stats_archiver", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == f"stats-archiver {__version__}"
