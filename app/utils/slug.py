import re
import unicodedata


def slugify(value: str) -> str:
    """Lowercase ASCII slug. Returns "" when nothing usable remains."""
    ascii_text = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")