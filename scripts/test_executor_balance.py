#!/usr/bin/env python3
"""The rebalance plan equalises pending-per-slot and never exceeds what is movable."""
from executor_balance import controller_only, plan

P = lambda repo, pending, slots: {"repository": repo, "pending": pending, "running": 0, "slots": slots, "open_slots": slots}


def test_moves_to_equalise():
    r = plan(P("a", 80, 20), P("b", 0, 20), 80, 0)
    assert r == {"from": "a", "to": "b", "move": 40}


def test_weights_by_slots():
    r = plan(P("a", 60, 20), P("b", 0, 40), 60, 0)
    assert r["move"] == 40 and r["from"] == "a"  # 20 left over 20 slots, 40 over 40


def test_capped_by_movable():
    assert plan(P("a", 80, 20), P("b", 0, 20), 5, 0)["move"] == 5


def test_balanced_and_empty():
    assert plan(P("a", 10, 20), P("b", 10, 20), 10, 10)["move"] == 0
    assert plan(P("a", 0, 20), P("b", 0, 20), 0, 0) == {"from": None, "to": None, "move": 0}
    assert plan(P("a", 5, 0), P("b", 0, 20), 5, 0)["move"] == 0


def test_direction_reverses():
    r = plan(P("a", 0, 20), P("b", 30, 20), 0, 30)
    assert r["from"] == "b" and r["to"] == "a" and r["move"] == 15


def test_controller_list_is_read_from_the_worker():
    names = controller_only()
    assert ".github/workflows/gateway.yml" in names and ".github/workflows/version-contract-sync.yml" in names


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("executor balance ok")
