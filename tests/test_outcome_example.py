import runpy
from pathlib import Path

DEMO = Path(__file__).resolve().parents[1] / "examples" / "outcome-check" / "demo.py"


def test_readme_demo_catches_the_false_done():
    out = runpy.run_path(str(DEMO))["main"]()
    assert out["right_total"]["status"] == "DONE_VERIFIED"
    assert out["right_total"]["false_done"] is False
    assert out["wrong_total"]["status"] == "FAILED_OUTCOME"
    assert out["wrong_total"]["false_done"] is True
