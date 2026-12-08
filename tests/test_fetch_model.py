import pytest

import fetch_model
from conftest import FakeSentenceTransformers
from default_model import DEFAULT_MODEL, MEASURED_REVISIONS


def test_main_loads_the_default_model_on_the_cpu_in_its_measured_revision(
    sentence_transformers: FakeSentenceTransformers,
) -> None:
    fetch_model.main()

    assert sentence_transformers.loaded == [(DEFAULT_MODEL, "cpu")]
    assert sentence_transformers.loaded_revisions == [MEASURED_REVISIONS[DEFAULT_MODEL]]


def test_main_reports_the_profile_of_the_stored_model(
    sentence_transformers: FakeSentenceTransformers, capsys: pytest.CaptureFixture[str]
) -> None:
    fetch_model.main()

    output = capsys.readouterr().out
    assert f"Model {DEFAULT_MODEL} v revizi {MEASURED_REVISIONS[DEFAULT_MODEL]}" in output


def test_main_exits_with_a_message_when_the_model_cannot_be_loaded(
    sentence_transformers: FakeSentenceTransformers, capsys: pytest.CaptureFixture[str]
) -> None:
    del sentence_transformers.hub[DEFAULT_MODEL]

    with pytest.raises(SystemExit) as exit_info:
        fetch_model.main()

    assert exit_info.value.code == 1
    assert capsys.readouterr().err.startswith("Chyba: ")
