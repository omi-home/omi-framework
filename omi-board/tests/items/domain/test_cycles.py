from omi_board.items.domain.cycles import cycle_path


def test_cycle_path_returns_the_loop():
    assert cycle_path(1, 2, {2: [3], 3: [1]}.get) == [1, 2, 3, 1]


def test_cycle_path_none_when_no_loop():
    assert cycle_path(1, 2, {2: [3], 3: []}.get) is None
    assert cycle_path(1, 2, lambda i: {2: [3]}.get(i, [])) is None


def test_cycle_path_direct_back_edge():
    assert cycle_path(1, 2, {2: [1]}.get) == [1, 2, 1]
