"""Small, dependency-free text helpers shared by retrieval, grading and plagiarism checks."""
import re

STOPWORDS = frozenset(
    """a about above after again all also am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has have
    having he her here hers herself him himself his how i if in into is it its itself just me more most
    my myself no nor not now of off on once only or other our ours ourselves out over own same she should
    so some such than that the their theirs them themselves then there these they this those through to
    too under until up very was we were what when where which while who whom why will with would you your
    yours yourself yourselves""".split()
)
_TOKEN = re.compile(r"[a-z0-9]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\n{2,}")


def stem(word: str) -> str:
    """Very light suffix stripping, enough to match 'plants'/'plant' and 'travelling'/'travel'."""
    if len(word) <= 3 or word.isdigit():
        return word
    for suffix in ("ing", "edly", "ed", "ies", "es", "s", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            base = word[: -len(suffix)]
            return base + "y" if suffix == "ies" else base
    return word


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower().replace("’", "'"))


def content_terms(text: str) -> list[str]:
    return [stem(token) for token in tokenize(text) if token not in STOPWORDS and len(token) > 1]


def split_sentences(text: str, min_words: int = 3) -> list[str]:
    cleaned = re.sub(r"[ \t]+", " ", text.replace("\r", ""))
    cleaned = re.sub(r"(?<![.!?:])\n(?!\n)", " ", cleaned)
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(cleaned)]
    return [part for part in parts if len(part.split()) >= min_words]


def round_half(value: float) -> float:
    """Round to the nearest 0.5."""
    return round(value * 2) / 2
