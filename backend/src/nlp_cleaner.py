"""Light text clean-up used by the exploration notebooks (regex only, no spaCy / spell-checker downloads)."""
import re

from src.textutils import STOPWORDS, tokenize


class NLPCleaner:
    def normalize_whitespace(self, text: str) -> str:
        return re.sub(r"\s+", " ", text or "").strip()

    def clean_text(self, text: str) -> str:
        """Lower-case, strip punctuation and stop-words."""
        return " ".join(t for t in tokenize(text or "") if t not in STOPWORDS and not t.isdigit())
