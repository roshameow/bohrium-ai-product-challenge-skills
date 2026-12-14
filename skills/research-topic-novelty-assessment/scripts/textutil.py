#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic text utilities: normalisation, sentence segmentation,
tokenisation (Latin + CJK), exact-offset locators and a small BM25 index.

Standard library only.  Every routine is pure: the same input produces the
same output on every run and on every machine.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

_WS_RE = re.compile(r"[ \t\u00a0\u2000-\u200b\u3000]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")


def normalize(text):
    """NFKC-normalise and collapse horizontal whitespace; keep newlines."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00ad", "")
    text = _WS_RE.sub(" ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def one_line(text):
    return _WS_RE.sub(" ", normalize(text).replace("\n", " ")).strip()


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Sentence segmentation with exact offsets
# ---------------------------------------------------------------------------

_CJK_END = "。！？；!?;"
_EN_END = ".!?;"
_ABBREV = {
    "e.g", "i.e", "et al", "fig", "figs", "eq", "eqs", "vs", "cf", "no",
    "approx", "ref", "refs", "sec", "dr", "prof", "st", "al", "inc", "vol",
    "pp", "p", "resp", "min", "max", "suppl", "tab", "app", "ch",
}
_OPEN_BRACKETS = "([{（【「『“‘"
_CLOSE_BRACKETS = ")]}）】」』”’"


def _prev_word(text, idx):
    j = idx - 1
    while j >= 0 and (text[j].isalnum() or text[j] in ".-_"):
        j -= 1
    return text[j + 1:idx].strip().lower()


def split_sentences(text):
    """Split normalised text into sentences, returning (start, end, text).

    Offsets are relative to ``text``; ``text[start:end]`` equals the returned
    sentence exactly (leading/trailing whitespace included in the span but
    stripped in the payload is avoided: the payload is the exact slice).
    """
    spans = []
    n = len(text)
    start = 0
    i = 0
    while i < n:
        ch = text[i]
        boundary = False
        nxt = text[i + 1] if i + 1 < n else ""
        if ch in _CJK_END:
            boundary = True
        elif ch == "\n":
            if i + 1 < n and text[i + 1] == "\n":
                boundary = True
        elif ch in _EN_END:
            if ch == ".":
                word = _prev_word(text, i)
                if word in _ABBREV or (len(word) == 1 and word.isalpha()):
                    boundary = False
                elif nxt.isdigit() and word.isdigit():
                    boundary = False
                elif nxt and not (nxt.isspace() or nxt in _CLOSE_BRACKETS or
                                  nxt in '"\'”’'):
                    boundary = False
                else:
                    boundary = True
            elif ch == ";" and not (nxt and nxt.isspace()):
                boundary = False
            else:
                boundary = True
        if boundary:
            # absorb closing brackets and quotes that belong to the sentence
            end = i + 1
            while end < n and (text[end] in _CLOSE_BRACKETS or
                               text[end] in "\"'”’"):
                end += 1
            # absorb one following whitespace unit if present
            while end < n and text[end] in " \t":
                end += 1
            piece = text[start:end]
            if piece.strip():
                spans.append((start, end, piece))
            start = end
            i = end
            continue
        i += 1
    if start < n:
        piece = text[start:n]
        if piece.strip():
            spans.append((start, n, piece))
    # trim trailing whitespace-only fragments, keep offsets exact
    cleaned = []
    for s, e, piece in spans:
        stripped = piece.rstrip()
        if stripped:
            cleaned.append((s, s + len(stripped), stripped))
    return cleaned


# ---------------------------------------------------------------------------
# Tokenisation
# ---------------------------------------------------------------------------

_LATIN_RE = re.compile(r"[a-z0-9][a-z0-9+#._\-]*[a-z0-9+#]|[a-z0-9]")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")

STOPWORDS = set("""
a an the and or but if then than that this these those of in on at to for from by
with without into onto over under between among within during before after above
below as is are was were be been being do does did doing have has had having it its
itself we our ours us they their theirs them he she his her you your i me my mine
not no nor so such can could may might must shall should will would about across
also more most less least very much many few both each either neither other others
another some any all once only own same too s t just now here there when where why
how what which who whom whose while because although though however therefore thus
hence moreover furthermore nevertheless nonetheless whereas whether via per se
et al e g i etc vs cf figure table section eq ref supplementary supplementary
""".split())


_INFLECT = (("ies", "y"), ("sses", "ss"), ("ing", ""), ("edly", ""),
            ("ed", ""), ("es", ""), ("s", ""))
_DERIV = ("ations", "ation", "utions", "ution", "itions", "ition", "tions",
          "tion", "sions", "sion", "ions", "ion", "ments", "ment", "nesses",
          "ness", "ities", "ity", "ances", "ance", "ences", "ence", "ically",
          "ally", "ory", "ive", "ous", "ical", "ic", "ly")


def _stem(word):
    if len(word) <= 4:
        return word
    base = word
    for suffix, repl in _INFLECT:
        if base.endswith(suffix) and len(base) - len(suffix) >= 4:
            candidate = base[: len(base) - len(suffix)] + repl
            if candidate and candidate not in STOPWORDS:
                base = candidate
                break
    for suffix in _DERIV:
        if base.endswith(suffix) and len(base) - len(suffix) >= 6:
            candidate = base[: len(base) - len(suffix)]
            if candidate and candidate not in STOPWORDS:
                base = candidate
                break
    return base


def tokens(text):
    """Return content tokens: lowercased Latin stems + CJK unigrams/bigrams."""
    out = []
    low = unicodedata.normalize("NFKC", text or "").lower()
    for match in _LATIN_RE.finditer(low):
        raw = match.group(0).strip("._-")
        if not raw:
            continue
        parts = [raw] + [p for p in re.split(r"[.\-_]", raw) if p]
        for part in parts:
            if part.isdigit():
                if len(part) >= 2:
                    out.append(part)
                continue
            if len(part) < 2 or part in STOPWORDS:
                continue
            out.append(_stem(part))
    for match in _CJK_RE.finditer(low):
        run = match.group(0)
        for ch in run:
            if ch not in STOPWORDS:
                out.append(ch)
        for k in range(len(run) - 1):
            out.append(run[k:k + 2])
    return out


def content_terms(text, limit=None):
    """Ordered distinct content tokens (first occurrence order)."""
    seen = set()
    out = []
    for tok in tokens(text):
        if tok in seen:
            continue
        seen.add(tok)
        out.append(tok)
        if limit and len(out) >= limit:
            break
    return out


def token_set(text):
    return set(tokens(text))


def jaccard(a, b):
    if not a and not b:
        return 1.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def overlap_coefficient(query, passage):
    """Share of query tokens present in the passage (0..1)."""
    if not query:
        return 0.0
    return len(query & passage) / float(len(query))


def clip(text, limit=300):
    text = one_line(text)
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    if cut < limit * 0.6:
        cut = limit
    return text[:cut].rstrip() + "…"


# ---------------------------------------------------------------------------
# BM25
# ---------------------------------------------------------------------------

class BM25:
    """Minimal deterministic BM25 over token lists."""

    def __init__(self, docs, k1=1.2, b=0.75):
        self.k1 = k1
        self.b = b
        self.docs = [list(d) for d in docs]
        self.n = len(self.docs)
        self.tf = []
        self.dl = []
        self.df = {}
        for doc in self.docs:
            counts = {}
            for tok in doc:
                counts[tok] = counts.get(tok, 0) + 1
            self.tf.append(counts)
            self.dl.append(len(doc))
            for tok in counts:
                self.df[tok] = self.df.get(tok, 0) + 1
        self.avgdl = (sum(self.dl) / float(self.n)) if self.n else 0.0

    def idf(self, tok):
        df = self.df.get(tok, 0)
        return math.log(1.0 + (self.n - df + 0.5) / (df + 0.5))

    def score(self, query):
        if not self.n or not query:
            return [0.0] * self.n
        scores = [0.0] * self.n
        # sorted: float accumulation order must not depend on the hash seed
        for tok in sorted(set(query)):
            idf = self.idf(tok)
            if idf <= 0:
                continue
            for idx in range(self.n):
                freq = self.tf[idx].get(tok, 0)
                if not freq:
                    continue
                dl = self.dl[idx] or 1
                denom = freq + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                scores[idx] += idf * (freq * (self.k1 + 1)) / (denom or 1)
        return scores

    def top(self, query, limit=5):
        scores = self.score(query)
        order = sorted(range(self.n), key=lambda i: (-scores[i], i))
        return [(i, scores[i]) for i in order[:limit] if scores[i] > 0]
