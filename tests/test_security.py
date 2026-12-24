import pytest

from app.core.security import (
    COMMON_PASSWORDS_PATH,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    WeakPasswordError,
    _normalize_for_denylist,
    hash_password,
    load_common_passwords,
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


# ----------------------------------------- Phase B6: common-password denylist (L-3)
def test_common_password_denylist_is_substantial_normalized_and_deterministic() -> None:
    denylist = load_common_passwords()
    assert len(denylist) >= 400
    assert denylist is load_common_passwords()
    assert all(entry == _normalize_for_denylist(entry) for entry in denylist)

    # Raw file has no blank/comment-free duplicates or un-normalized entries.
    raw_entries = [
        line.strip()
        for line in COMMON_PASSWORDS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(raw_entries) == len(set(raw_entries))
    assert all(entry == _normalize_for_denylist(entry) for entry in raw_entries)


@pytest.mark.parametrize(
    "password",
    [
        # Original 10 (with letter+digit requirement)
        "password1",
        "password123",
        "qwerty123",
        "iloveyou1",
        "admin123",
        "welcome1",
        "letmein123",
        # Newly added categories
        "1qaz2wsx",
        "P@ssw0rd1",
        "Summer2026",
        "Eventora123",
        "Changeme123",
        "Test1234",
        "Postgres1",
        "Mumbai123",
        "Cricket123",
        "Asdfghjkl1",
        "Admin2026",
        # Case, whitespace, NFKC compatibility, and trivial trailing punctuation variants
        "PASSWORD123",
        "  Password123  ",
        "Ｐａｓｓｗｏｒｄ１２３",
        "Password123!",
        "Welcome1!",
        "Admin123.",
        "Qwerty123!!",
    ],
)
def test_common_passwords_and_trivial_variants_are_rejected_without_echoing(
    password: str,
) -> None:
    with pytest.raises(WeakPasswordError) as exc_info:
        validate_password_strength(password)
    msg = str(exc_info.value)
    assert msg == "This password is too common. Choose a different password."
    assert password not in msg


@pytest.mark.parametrize(
    "password",
    [
        "A1bcdefg",                      # exact min length (8)
        "a1" * (MAX_PASSWORD_LENGTH // 2),  # exact max length (128)
        "Sup3rSecret!",
        "V4l!d-M0untain-R1ver",
        "Passphrase-2026-Kite!",
        "Password123-Unique-Hawk-9",     # contains common word but is genuinely distinct
        "Welcome-Fjord-77",
        "pässwörd-密码-9",               # unicode passphrase
        "Café-Rivière-42!",              # accented unicode
    ],
)
def test_strong_and_boundary_passwords_are_accepted(password: str) -> None:
    assert MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
    validate_password_strength(password)


@pytest.mark.parametrize(
    "password",
    [
        "Ab1cde7",                       # 7 chars (min - 1)
        "A" + "1" * MAX_PASSWORD_LENGTH, # 129 chars (max + 1)
    ],
)
def test_password_length_boundaries_outside_limits_are_rejected(password: str) -> None:
    with pytest.raises(WeakPasswordError):
        validate_password_strength(password)


def test_denylist_normalization_does_not_alter_hashed_password() -> None:
    raw = "  Unique-Päss-42  "
    validate_password_strength(raw)
    hashed = hash_password(raw)
    assert hashed.startswith("$argon2id$")
    assert verify_password(raw, hashed) is True
    assert verify_password(raw.strip(), hashed) is False
    assert verify_password(raw.casefold(), hashed) is False


def test_load_common_passwords_missing_file_raises(monkeypatch, tmp_path) -> None:
    from app.core import security

    security.load_common_passwords.cache_clear()
    monkeypatch.setattr(security, "COMMON_PASSWORDS_PATH", tmp_path / "does_not_exist.txt")
    try:
        with pytest.raises(FileNotFoundError):
            security.load_common_passwords()
    finally:
        security.load_common_passwords.cache_clear()


def test_load_common_passwords_invalid_utf8_raises(monkeypatch, tmp_path) -> None:
    from app.core import security

    bad_file = tmp_path / "bad_utf8.txt"
    bad_file.write_bytes(b"\xff\xfe\x00\x80")
    security.load_common_passwords.cache_clear()
    monkeypatch.setattr(security, "COMMON_PASSWORDS_PATH", bad_file)
    try:
        with pytest.raises(UnicodeDecodeError):
            security.load_common_passwords()
    finally:
        security.load_common_passwords.cache_clear()


@pytest.mark.parametrize(
    "content",
    [
        "",
        "   \n\t\n  ",
        "# Only comments\n   # Another comment\n",
    ],
)
def test_load_common_passwords_empty_or_comment_only_raises_runtime_error(
    monkeypatch, tmp_path, content: str
) -> None:
    from app.core import security

    empty_file = tmp_path / "empty.txt"
    empty_file.write_text(content, encoding="utf-8")
    security.load_common_passwords.cache_clear()
    monkeypatch.setattr(security, "COMMON_PASSWORDS_PATH", empty_file)
    try:
        with pytest.raises(RuntimeError, match="empty"):
            security.load_common_passwords()
    finally:
        security.load_common_passwords.cache_clear()


def test_load_common_passwords_valid_file_is_cached(monkeypatch, tmp_path) -> None:
    from app.core import security

    valid_file = tmp_path / "valid.txt"
    valid_file.write_text("# Header\n\n  Password123  \nAdmin2026\n", encoding="utf-8")
    security.load_common_passwords.cache_clear()
    monkeypatch.setattr(security, "COMMON_PASSWORDS_PATH", valid_file)
    try:
        first = security.load_common_passwords()
        assert first == frozenset({"password123", "admin2026"})
        # Overwriting the file must not trigger a re-read while cached.
        valid_file.unlink()
        second = security.load_common_passwords()
        assert second is first
    finally:
        security.load_common_passwords.cache_clear()


def test_app_startup_fails_fast_when_denylist_is_empty(monkeypatch, tmp_path) -> None:
    from fastapi.testclient import TestClient
    from app.core import security
    from app.main import app

    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("# no entries\n", encoding="utf-8")
    security.load_common_passwords.cache_clear()
    monkeypatch.setattr(security, "COMMON_PASSWORDS_PATH", empty_file)
    try:
        with pytest.raises(RuntimeError, match="empty"):
            with TestClient(app):
                pass
    finally:
        security.load_common_passwords.cache_clear()