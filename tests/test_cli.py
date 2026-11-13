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


def test_runs_as_a_module():
    result = subprocess.run(
        [sys.executable, "-m", "stats_archiver", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == f"stats-archiver {__version__}"
