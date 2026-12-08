from default_model import DEFAULT_BACKEND, DEFAULT_MODEL, MEASURED_REVISIONS, model_choice
from embedding_backends import ModelChoice


def test_model_choice_takes_a_measured_model_in_its_measured_revision() -> None:
    choice = model_choice(DEFAULT_BACKEND, DEFAULT_MODEL)

    assert choice == ModelChoice(DEFAULT_BACKEND, DEFAULT_MODEL, MEASURED_REVISIONS[DEFAULT_MODEL])


def test_model_choice_prefers_the_given_revision() -> None:
    choice = model_choice(DEFAULT_BACKEND, DEFAULT_MODEL, "main")

    assert choice.revision == "main"


def test_model_choice_takes_a_model_that_was_not_measured_in_its_newest_revision() -> None:
    choice = model_choice(DEFAULT_BACKEND, "intfloat/multilingual-e5-small")

    assert choice.revision is None


def test_default_model_is_bge_m3_in_the_process() -> None:
    assert (DEFAULT_BACKEND, DEFAULT_MODEL) == ("sentence-transformers", "BAAI/bge-m3")
