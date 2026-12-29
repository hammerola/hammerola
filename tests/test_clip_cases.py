"""The cases the page's reader of a `.clip` file is held to are what clip.py says.

ui/tests/fixtures/clip-cases.json is written from clip.py by make_clip_cases.py beside it, and
ui/tests/clip.test.js compares ui/src/clip.js with it. Here the generator runs again: a change of
clip.py that moves a part, the camera, a label or a word of a refusal fails until the file is
written again (`make clip-cases`), and then the JS suite fails until clip.js follows. What the
numbers have to be is tests/test_skill_clip.py's.
"""

import importlib.util
import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "ui" / "tests" / "fixtures"
_SPEC = importlib.util.spec_from_file_location("make_clip_cases", FIXTURES / "make_clip_cases.py")
make_clip_cases = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(make_clip_cases)

# Millimetres and pixels: a thousandth of a millionth of the model, which is some 100 mm.
TOLERANCE = 1e-7


def assert_same(fresh, committed, where):
    if isinstance(committed, dict):
        assert sorted(fresh) == sorted(committed), where
        for key in committed:
            assert_same(fresh[key], committed[key], f"{where}.{key}")
    elif isinstance(committed, list):
        assert len(fresh) == len(committed), where
        for index, (one, other) in enumerate(zip(fresh, committed)):
            assert_same(one, other, f"{where}[{index}]")
    elif isinstance(committed, float):
        assert fresh == pytest.approx(committed, abs=TOLERANCE, rel=0), where
    else:
        assert fresh == committed, where


def test_the_committed_cases_are_what_clip_py_says():
    committed = json.loads((FIXTURES / "clip-cases.json").read_text(encoding="utf-8"))
    assert_same(make_clip_cases.cases(), committed, "cases")
