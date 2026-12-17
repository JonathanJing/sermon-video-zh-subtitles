"""English punctuation and abbreviation rules shared by the weekly Layer 1 producers."""
from __future__ import annotations

import re

CLOSERS = "\"'”’)]}"
END = (".", "?", "!")
# A period inside these is not a sentence end: the multi-dot list of source/mfa_alignment.py.
ABBREVIATIONS = frozenset((
    "a.d.", "b.c.", "b.c.e.", "c.e.", "u.s.", "u.k.", "u.n.", "e.g.", "i.e.", "vs.", "etc.", "a.m.", "p.m.",
    "ph.d.", "jr.", "sr.", "dr.", "mr.", "mrs.", "ms.", "st.", "rev.", "prof.", "cf.",
))
TITLE = re.compile(r"(?:Dr|Mr|Mrs|Ms|St|Rev|Prof|Jr|Sr|Gen|Sen|Gov|Lt|Col|Capt|Sgt|Fr|Pr)\.", re.I)
INITIALS = re.compile(r"\.?(?:[A-Z]\.)+")
# Book abbreviations, only before a number ("Rom. 8", "Matt. 5:3").
BOOKS = frozenset(("gen", "ex", "exod", "lev", "num", "deut", "josh", "judg", "sam", "kgs", "chr", "neh", "esth",
                   "ps", "psa", "prov", "eccl", "isa", "jer", "lam", "ezek", "dan", "hos", "mic", "hab", "zech",
                   "mal", "matt", "mk", "lk", "jn", "rom", "cor", "gal", "eph", "phil", "col", "thess", "tim",
                   "tit", "philem", "heb", "jas", "pet", "jud", "rev"))


def binds_forward(token: str) -> bool:
    """A title or an initial belongs with the word after it ("Dr. Smith", "C. S. Lewis", "the U.S. church")."""
    bare = token.rstrip(CLOSERS)
    return bool(TITLE.fullmatch(bare) or (INITIALS.fullmatch(bare) and bare != "I."))


def not_an_end(token: str, following: str | None = None) -> bool:
    bare = token.rstrip(CLOSERS)
    if binds_forward(bare) or bare.lower() in ABBREVIATIONS:
        return True
    return bool(following and following[:1].isdigit() and bare.lower().rstrip(".") in BOOKS)


def closes(text: str, following: str | None = None) -> bool:
    return text.rstrip(CLOSERS).endswith(END) and not not_an_end(text, following)
