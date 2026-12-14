"""Which textbook sentences are usable as *reference content* (expected-answer points, marking-scheme points).

Textbook pages also contain exercise instructions, spelling drills, quotations, teacher notes, numbered items and headings
glued to the following sentence. Those are valid retrieval context but must never become "the expected answer".
Shared by the app (src/marking_scheme.py) and the dataset builder (training/teacher_dataset.py).
"""
import re

IMPERATIVE = re.compile(
    r"^(ask|look|find|write|read|think|discuss|tell|talk|try|count|draw|make|use|choose|observe|collect|share|listen|say|do|fill|"
    r"complete|match|circle|tick|let|help|guess|imagine|remember|see|go|come|take|put|show|play|sing|act|speak|name|list|give|"
    r"measure|cut|fold|arrange|check|compare|decide|identify|mark|pick|solve|sort|visit|wonder|keep|encircle|underline|rewrite|rearrange|"
    r"unscramble|spell|pronounce|replace|change|add|form|frame|punctuate|correct|supply|select|insert|label|trace|copy|repeat|recite|rhyme|"
    r"touch|move|close|open|shut|stand|sit|hold|blink|point|clap|jump|hop|skip|walk|run|turn|bend|stretch|shake|tap|press|wave|nod|encourage)\b", re.I)
EXERCISE_WORDS = re.compile(
    r"\d|\.{2,}|_|•|[“”\"?]|\b(?:teacher|learners?|assessment|textbook|activity|activities|worksheet|tick|boxes|note|page|chapter|unit|grade|"
    r"let us (?:do|think|speak|write|play|recite)|note to (?:the )?teacher|revisit)\b",
    re.I)
HEADING_GLUE = re.compile(r"^(?:[A-Z][\w’'-]*\s+){3,}[A-Z]")
COMMON_START = re.compile(r"^(?:The|A|An|In|On|At|It|He|She|They|We|My|Our|His|Her)\b")


def is_reference_clause(text: str) -> bool:
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    if not (6 <= len(words) <= 40 and text[0].isupper() and text[-1] in ".!"):
        return False
    if EXERCISE_WORDS.search(text) or IMPERATIVE.match(text):
        return False
    if HEADING_GLUE.match(text) and not COMMON_START.match(text):
        return False
    if re.match(r"^(?:[A-Z][\w’'-]*\s+){3,}", text) and not COMMON_START.match(text):
        return False  # a title run ("Papa's Spectacles Today ...") in front of the sentence
    if sum(1 for w in words[1:] if w[0].isupper() and w != "I") >= 3:
        return False  # poem lines / headings: several capitalised words in the middle of one clause
    prefixes = [w[:3] for w in (x.lower().strip(".,;:!") for x in words) if len(w) >= 4]
    if sum(1 for a, b in zip(prefixes, prefixes[1:]) if a == b) >= 3:
        return False  # spelling drill: runs of near-identical words ("water weter watter ... house houze hause")
    # spelling drills / word lists: many short tokens repeating similar letters, no verbs -> too few distinct long words
    letters = [w.lower().strip(".,;:!") for w in words]
    if len(set(letters)) < 0.7 * len(letters):
        return False
    return True
