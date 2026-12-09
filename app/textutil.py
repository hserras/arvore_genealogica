import unicodedata


def normalize_text(text: str) -> str:
    """Minúsculas e sem acentos, para pesquisas insensíveis a maiúsculas e diacríticos."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold().strip()
