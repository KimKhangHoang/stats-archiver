import pytest

from stats_archiver.config import ConfigError, database_url, github_settings


def test_database_url_is_read():
    assert database_url({"DATABASE_URL": " postgresql://db/stats "}) == "postgresql://db/stats"


def test_a_missing_database_url_is_reported():
    with pytest.raises(ConfigError, match="DATABASE_URL is not set"):
        database_url({})


def test_github_settings_are_read():
    settings = github_settings(
        {"GH_TRAFFIC_TOKEN": "token", "GH_TRAFFIC_REPOS": "octocat/one, octocat/two.js ,"}
    )

    assert settings.token == "token"
    assert settings.repos == ("octocat/one", "octocat/two.js")


@pytest.mark.parametrize(
    ("env", "missing"),
    [
        ({"GH_TRAFFIC_REPOS": "octocat/one"}, "GH_TRAFFIC_TOKEN"),
        ({"GH_TRAFFIC_TOKEN": "token"}, "GH_TRAFFIC_REPOS"),
        ({"GH_TRAFFIC_TOKEN": "token", "GH_TRAFFIC_REPOS": " , "}, "GH_TRAFFIC_REPOS"),
    ],
)
def test_missing_github_settings_are_reported(env, missing):
    with pytest.raises(ConfigError, match=f"{missing} is not set"):
        github_settings(env)


def test_a_repo_without_an_owner_is_rejected():
    with pytest.raises(ConfigError, match="owner/name"):
        github_settings({"GH_TRAFFIC_TOKEN": "token", "GH_TRAFFIC_REPOS": "octocat/one,two"})
