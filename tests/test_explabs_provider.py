"""Explabs provider rules: only verified-free model ids pass the paid guard."""
import pytest

from rashi.llm_agent import make_agent


def test_explabs_allows_verified_free_models():
    make_agent("explabs", "ergo-1.0:free", "k", client=object())
    make_agent("explabs", "gpt-6-luna", "k", client=object())


def test_explabs_refuses_other_models_without_paid_opt_in():
    with pytest.raises(ValueError, match="paid model refused on explabs"):
        make_agent("explabs", "ergo-1.0", "k", client=object())
    with pytest.raises(ValueError, match="paid model refused on explabs"):
        make_agent("explabs", "claude-fable-5.2:free-but-really-paid", "k", client=object())
    # explicit opt-in still works (his own choice to spend)
    make_agent("explabs", "ergo-1.0", "k", client=object(), allow_paid=True)


def test_council_default_is_ergo_free():
    from rashi.__main__ import COUNCIL_MODELS
    assert COUNCIL_MODELS["explabs"] == "ergo-1.0:free"


def test_task_routing_prefers_ergo_for_coding_ernie_for_open():
    from rashi.__main__ import find_llm
    env = {"EXPLABS_API_KEY": "e", "KENARI_API_KEY": "k"}
    assert find_llm(env, task="coding") == ("explabs", "ergo-1.0:free", "e")
    assert find_llm(env, task="open") == ("kenari", "ernie-5-5-flash-preview:free", "k")
    # falls through to the other provider when the preferred one has no key
    assert find_llm({"KENARI_API_KEY": "k"}, task="coding") == ("kenari", "ernie-5-5-flash-preview:free", "k")


def test_token_floors_cover_ergo():
    from rashi.llm_agent import MODEL_TOKEN_FLOORS, OPEN_ENDED_TOKEN_FLOORS
    assert MODEL_TOKEN_FLOORS["ergo-1.0:free"] >= 900
    assert OPEN_ENDED_TOKEN_FLOORS["ergo-1.0:free"] >= 32768
