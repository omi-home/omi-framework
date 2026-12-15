from omi_board.items.domain.cycles import cycle_path

def test_cycle_path_returns_the_loop():
    assert cycle_path(1, 2, {2: [3], 3: [1]}.get) == [1, 2, 3, 1]
