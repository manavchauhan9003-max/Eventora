import re

from app.core.security import generate_refresh_token, hash_refresh_token


def test_generated_tokens_are_long_and_unique() -> None:
    first, _ = generate_refresh_token()
    second, _ = generate_refresh_token()

    assert first != second
    assert len(first) >= 60


def test_hash_is_deterministic_sha256_hex() -> None:
    raw, stored = generate_refresh_token()

    assert stored == hash_refresh_token(raw)
    assert re.fullmatch(r"[0-9a-f]{64}", stored)


def test_stored_value_does_not_contain_the_raw_token() -> None:
    raw, stored = generate_refresh_token()

    assert raw not in stored