"""The scenario clock is pinned, so every message of a demo session has the same `at`. History is read with
`ORDER BY at, message_id`, so message and turn IDs must sort in creation order or the transcript the model sees
(and the chat the driver reloads) comes back shuffled."""
from capacity.engine import new_id


def test_message_ids_sort_in_creation_order():
    ids = [new_id("MSG") for _ in range(5000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


def test_turn_ids_sort_in_creation_order():
    ids = [new_id("TURN") for _ in range(500)]
    assert ids == sorted(ids)


def test_other_ids_keep_their_format():
    assert len(new_id("HLD")) == len("HLD-") + 10
