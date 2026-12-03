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
