import pytest

from stats_archiver.batch import PartialFailure, archive_each


def test_the_rows_saved_for_every_name_are_added_up():
    assert archive_each(["a", "b", "c"], {"a": 2, "b": 3, "c": 4}.__getitem__) == 9


def test_a_failure_does_not_stop_the_names_after_it():
    tried: list[str] = []

    def archive_one(name: str) -> int:
        tried.append(name)
        if name == "b":
            raise RuntimeError("b is broken")
        return 5

    with pytest.raises(PartialFailure) as failure:
        archive_each(["a", "b", "c"], archive_one)

    assert tried == ["a", "b", "c"]
    assert failure.value.rows_written == 10
    assert list(failure.value.failures) == ["b"]
    assert str(failure.value) == "1 failed: b: b is broken"


def test_an_error_without_a_message_is_described_by_its_type():
    def archive_one(name: str) -> int:
        raise TimeoutError

    with pytest.raises(PartialFailure, match="1 failed: a: TimeoutError"):
        archive_each(["a"], archive_one)
