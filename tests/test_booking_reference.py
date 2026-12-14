import re

from app.utils.reference import generate_booking_reference


def test_reference_format() -> None:
    assert re.fullmatch(r"EVT-[A-HJ-NP-Z2-9]{8}", generate_booking_reference())


def test_references_are_effectively_unique() -> None:
    assert len({generate_booking_reference() for _ in range(5000)}) == 5000


def test_references_avoid_look_alike_characters() -> None:
    sample = "".join(generate_booking_reference()[4:] for _ in range(500))

    assert not set(sample) & set("IO01")