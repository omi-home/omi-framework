import json

import pytest

from omi_board.runs.domain.run_fields import COLUMNS, TOKEN_COLUMNS, price, skills_json
from omi_board.shared.domain.errors import BoardError


def test_price_counts_every_token_kind():
    # Pins _price: 1000*1 + 500*2 + 2000*0.5 + 0*0 per million == 0.003.
    assert price({"input_tokens": 1000, "output_tokens": 500, "cache_read_tokens": 2000,
                  "cache_creation_tokens": 0},
                 {"input": 1.0, "output": 2.0, "cache_read": 0.5, "cache_write": 0}) == pytest.approx(0.003)
    assert price({t: None for t in TOKEN_COLUMNS},
                 {"input": 1.0, "output": 2.0, "cache_read": 0.5, "cache_write": 0}) is None
    assert price({"input_tokens": 1000, "output_tokens": 500, "cache_read_tokens": 2000,
                  "cache_creation_tokens": 0},
                 {"input": None, "output": None, "cache_read": None, "cache_write": None}) is None


def test_skills_json_round_trip_and_rejects_non_objects():
    assert json.loads(skills_json('{"omi-skills:execute": 2}')) == {"omi-skills:execute": 2}
    for bad in ("[1]", "{not json", '{"x": "two"}'):
        with pytest.raises(BoardError, match="--skills"):
            skills_json(bad)


def test_columns_shape():
    assert TOKEN_COLUMNS == ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")
    assert "harness_session" in COLUMNS and "skills" in COLUMNS
