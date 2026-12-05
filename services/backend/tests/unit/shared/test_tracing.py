"""`traceparent` handling: only a well-formed header is carried (R13)."""

import pytest

from fleet.shared.tracing import bind_traceparent, current_traceparent

VALID = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


@pytest.mark.unit
def test_a_well_formed_traceparent_is_kept() -> None:
    bind_traceparent(VALID)

    assert current_traceparent() == VALID


@pytest.mark.unit
@pytest.mark.parametrize("hostile", [VALID + "\n", VALID + "\nx: y", "\n" + VALID, "junk", ""])
def test_a_malformed_traceparent_is_dropped(hostile: str) -> None:
    bind_traceparent(hostile)

    assert current_traceparent() is None
