import pytest

from stats_archiver.config import (
    ConfigError,
    database_url,
    github_settings,
    goatcounter_settings,
)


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


def test_goatcounter_settings_are_read():
    settings = goatcounter_settings(
        {
            "GOATCOUNTER_SITES": "mysite, my-other-site ,",
            "GOATCOUNTER_TOKEN_MYSITE": "token-1",
            "GOATCOUNTER_TOKEN_MY_OTHER_SITE": "token-2",
        }
    )

    assert settings.sites == ("mysite", "my-other-site")
    assert settings.tokens == {"mysite": "token-1", "my-other-site": "token-2"}


def test_a_site_without_a_token_is_reported_by_variable_name():
    with pytest.raises(ConfigError, match="GOATCOUNTER_TOKEN_MYSITE is not set"):
        goatcounter_settings({"GOATCOUNTER_SITES": "mysite", "GOATCOUNTER_TOKEN_OTHER": "token"})


def test_missing_goatcounter_sites_are_reported():
    with pytest.raises(ConfigError, match="GOATCOUNTER_SITES is not set"):
        goatcounter_settings({"GOATCOUNTER_SITES": " , "})


@pytest.mark.parametrize("site", ["MySite", "my.site", "evil.example/x", "-site"])
def test_a_site_code_that_is_not_plain_is_rejected(site):
    with pytest.raises(ConfigError, match="lowercase site codes"):
        goatcounter_settings({"GOATCOUNTER_SITES": site})


def test_tokens_are_left_out_of_the_printed_settings():
    github = github_settings({"GH_TRAFFIC_TOKEN": "secret-1", "GH_TRAFFIC_REPOS": "octocat/one"})
    goatcounter = goatcounter_settings(
        {"GOATCOUNTER_SITES": "mysite", "GOATCOUNTER_TOKEN_MYSITE": "secret-2"}
    )

    assert "secret-1" not in repr(github)
    assert "secret-2" not in repr(goatcounter)
    assert "octocat/one" in repr(github)
    assert "mysite" in repr(goatcounter)
