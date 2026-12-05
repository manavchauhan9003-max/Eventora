import pytest

from app.core.security import (
    MAX_PASSWORD_LENGTH,
    WeakPasswordError,
    hash_password,
    validate_password_strength,
    verify_password,
)


def test_hash_is_argon2id_and_not_plaintext() -> None:
    hashed = hash_password("Sup3rSecret!")

    assert hashed.startswith("$argon2id$")
    assert "Sup3rSecret!" not in hashed


def test_same_password_gives_different_hashes() -> None:
    # Different random salt each time.
    assert hash_password("Sup3rSecret!") != hash_password("Sup3rSecret!")


def test_verify_accepts_correct_password() -> None:
    hashed = hash_password("Sup3rSecret!")

    assert verify_password("Sup3rSecret!", hashed) is True


def test_verify_rejects_wrong_password() -> None:
    hashed = hash_password("Sup3rSecret!")

    assert verify_password("sup3rsecret!", hashed) is False
    assert verify_password("", hashed) is False


def test_verify_returns_false_for_malformed_hash() -> None:
    assert verify_password("anything1", "not-a-real-hash") is False


def test_unicode_password_round_trip() -> None:
    hashed = hash_password("pässwörd-密码-9")

    assert verify_password("pässwörd-密码-9", hashed) is True


@pytest.mark.parametrize("password", ["Abcdef12", "a1" * 64, "correct horse 7"])
def test_valid_passwords_are_accepted(password: str) -> None:
    validate_password_strength(password)  # must not raise


@pytest.mark.parametrize(
    "password",
    [
        "Ab1",                           # too short
        "a1" * 65,                       # too long (130 chars)
        "x" * (MAX_PASSWORD_LENGTH + 1),
        "abcdefgh",                      # no digit
        "12345678",                      # no letter
        "Password123",                   # common (case-insensitive)
    ],
)
def test_weak_passwords_are_rejected(password: str) -> None:
    with pytest.raises(WeakPasswordError):
        validate_password_strength(password)