"""Release year lookup on the Discogs database (https://www.discogs.com/developers)."""
from __future__ import annotations

import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import httpx

SEARCH_URL = "https://api.discogs.com/database/search"
USER_AGENT = "Milongeria/1.3 +https://github.com/milongeria"
MIN_INTERVAL_S = 1.1            # 60 authenticated requests per minute

_lock = threading.Lock()
_last_call = 0.0


class DiscogsError(Exception):
    """Network failure, bad token or rate limit: the lookup could not be completed."""


def _throttle() -> None:
    global _last_call
    with _lock:
        wait = _last_call + MIN_INTERVAL_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()


def _search(params: dict, token: str, client: httpx.Client | None) -> list[dict]:
    _throttle()
    headers = {"Authorization": f"Discogs token={token.strip()}", "User-Agent": USER_AGENT}
    try:
        if client is not None:
            resp = client.get(SEARCH_URL, params=params, headers=headers)
        else:
            resp = httpx.get(SEARCH_URL, params=params, headers=headers, timeout=15)
    except httpx.HTTPError as exc:
        raise DiscogsError(type(exc).__name__) from exc
    if resp.status_code != 200:
        raise DiscogsError(f"http_{resp.status_code}")
    try:
        return resp.json().get("results", [])
    except ValueError as exc:
        raise DiscogsError("bad_json") from exc


MAX_REQUESTS = 6                # per track: 60 requests/minute is the Discogs limit
MAX_SUGGESTIONS = 8
MIN_SCORE = 0.6                 # title similarity needed to be proposed
STOP_WORDS = {"el", "la", "los", "las", "de", "del", "y", "en", "a", "un", "una", "al", "mi", "tu",
              "su", "que", "con", "por", "para", "the", "of", "and", "my", "in", "to", "me", "te"}
ORCHESTRA_WORDS = {"orquesta", "orquestra", "orchestra", "orquestas", "tipica", "tipico", "cuarteto",
                   "quinteto", "sexteto", "septeto", "octeto", "trio", "su", "y", "sus", "con", "and",
                   "his", "la", "el", "de", "del", "dir", "director", "conjunto", "typica"}
NOISE_WORDS = {"remasterizado", "remasterizada", "remastered", "remaster", "remasterisado", "version",
               "mono", "stereo", "live", "en vivo", "digitally"}


@dataclass
class YearResult:
    """Outcome of a lookup: a trusted year, or suggestions the user has to choose from."""
    year: int | None = None
    step: int = 0                                     # cascade step that answered (0 = nothing)
    suggestions: list[dict] = field(default_factory=list)
    requests: int = 0


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _fold(text: str) -> str:
    """Lower case, no accents, only letters/digits separated by single spaces."""
    t = strip_accents(text).lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def normalize_title(title: str) -> str:
    """Remove what taggers add around a title: track number, brackets, year, 'remasterizado'..."""
    t = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", title)           # (remasterizado) [tango]
    t = re.sub(r"^\s*\d{1,3}\s*[-.)_]\s*", "", t)                        # 01. / 1 - / 02)
    t = re.sub(r"\s[-–]\s*(19|20)\d{2}\s*$", "", t)                     # - 1938
    words = [w for w in _fold(t).split() if w not in NOISE_WORDS]
    return " ".join(words)


def split_artists(artist: str) -> list[str]:
    parts = re.split(r"\s*(?:/|;|\||&|\bfeat\.?|\bft\.?|\bcon\b|\by\b(?=\s+(?:su|sus)\b))\s*", artist, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p and p.strip()] or [artist]


def normalize_artist(artist: str) -> str:
    """'Di Sarli, Carlos' -> 'carlos di sarli'; drops 'Orquesta ... y su Orquesta Típica'."""
    first = split_artists(artist)[0]
    if "," in first:
        left, right = first.split(",", 1)
        first = f"{right.strip()} {left.strip()}"
    words = [w for w in _fold(first).split() if w not in ORCHESTRA_WORDS]
    return " ".join(words)


def artist_key(artist: str) -> str:
    """The family name: last word of the normalised artist ('Carlos Di Sarli' -> 'sarli')."""
    n = normalize_artist(artist).split()
    return n[-1] if n else ""


def distinctive_word(title: str) -> str:
    words = [w for w in normalize_title(title).split() if w not in STOP_WORDS and len(w) > 2]
    return max(words, key=len) if words else ""


def similarity(a: str, b: str) -> float:
    a, b = normalize_title(a), normalize_title(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    wa, wb = set(a.split()) - STOP_WORDS, set(b.split()) - STOP_WORDS
    if wa and wb and (wa <= wb or wb <= wa):          # one title contains all the words of the other
        ratio = max(ratio, 0.7)
    return ratio


def _search(params: dict, token: str, client: httpx.Client | None) -> list[dict]:
    _throttle()
    headers = {"Authorization": f"Discogs token={token.strip()}", "User-Agent": USER_AGENT}
    try:
        if client is not None:
            resp = client.get(SEARCH_URL, params=params, headers=headers)
        else:
            resp = httpx.get(SEARCH_URL, params=params, headers=headers, timeout=15)
    except httpx.HTTPError as exc:
        raise DiscogsError(type(exc).__name__) from exc
    if resp.status_code != 200:
        raise DiscogsError(f"http_{resp.status_code}")
    try:
        return resp.json().get("results", [])
    except ValueError as exc:
        raise DiscogsError("bad_json") from exc


def _year_of(r: dict) -> int | None:
    try:
        y = int(r.get("year"))
    except (TypeError, ValueError):
        return None
    return y if 1850 <= y <= time.gmtime().tm_year else None


def _years(results: list[dict]) -> list[int]:
    return [y for y in map(_year_of, results) if y]


def _split_result_title(r: dict) -> tuple[str, str]:
    """Discogs release titles are 'Artist - Album'. Returns (artist, album)."""
    raw = r.get("title") or ""
    if " - " in raw:
        a, b = raw.split(" - ", 1)
        return a.strip(), b.strip()
    return "", raw.strip()


def _matches_artist(r: dict, key: str) -> bool:
    return bool(key) and key in _fold(r.get("title") or "")


def _suggestions(results: list[dict], title: str, artist: str) -> list[dict]:
    """Same or similar titles, any artist. One entry per (artist, title), earliest year."""
    best: dict[tuple[str, str], dict] = {}
    for r in results:
        year = _year_of(r)
        if not year:
            continue
        r_artist, r_title = _split_result_title(r)
        score = max(similarity(title, r_title), similarity(title, r.get("title") or ""))
        if score < MIN_SCORE:
            continue
        k = (_fold(r_artist), normalize_title(r_title))
        cur = best.get(k)
        if cur is None or year < cur["year"]:
            best[k] = {"artist": r_artist, "title": r_title, "year": year, "score": round(score, 2),
                       "same_artist": bool(artist_key(artist)) and artist_key(artist) in _fold(r_artist)}
    out = sorted(best.values(), key=lambda x: (-x["score"], x["year"]))
    return out[:MAX_SUGGESTIONS]


def find_year_detailed(artist: str, title: str, token: str, *,
                       client: httpx.Client | None = None) -> YearResult:
    """Cascade from the most precise search to the widest (at most MAX_REQUESTS requests).

    Steps 1-3 look for the right artist: the year is trusted. Steps 4-6 drop the artist and only
    produce suggestions (same title by another orchestra, or close titles) for the user to pick.
    Raises DiscogsError when the answer could not be obtained.
    """
    if not (artist.strip() and title.strip() and token.strip()):
        return YearResult()
    t_norm, a_norm, a_key = normalize_title(title), normalize_artist(artist), artist_key(artist)
    res = YearResult()
    seen: list[dict] = []
    word = distinctive_word(title)

    def run(step: int, extra: dict) -> list[dict]:
        res.requests += 1
        out = _search({"type": "release", "per_page": 50, **extra}, token, client)
        res.step = step
        return out

    trusted = [
        (1, {"artist": artist, "track": title}, False),
        (2, {"artist": a_norm or artist, "track": t_norm or title}, False),
        (3, {"q": f"{a_key} {t_norm}".strip()}, True),
    ]
    tried: set[str] = set()
    for step, params, need_artist in trusted:
        sig = repr(sorted(params.items()))
        if sig in tried:
            continue
        tried.add(sig)
        results = run(step, params)
        seen.extend(results)
        pool = [r for r in results if _matches_artist(r, a_key)] if need_artist else results
        years = _years(pool)
        if years:
            res.year = min(years)
            return res
    wide = [
        (4, {"track": t_norm or title}),
        (5, {"q": t_norm or title}),
        (6, {"q": word} if word and word != t_norm else None),
    ]
    for step, params in wide:
        if params is None or res.requests >= MAX_REQUESTS:
            continue
        sig = repr(sorted(params.items()))
        if sig in tried:
            continue
        tried.add(sig)
        seen.extend(run(step, params))
        res.suggestions = _suggestions(seen, title, artist)
        if any(s["score"] >= 0.85 for s in res.suggestions) and step >= 4:
            break
    res.suggestions = _suggestions(seen, title, artist)
    if not res.suggestions:
        res.step = 0
    return res


def find_year(artist: str, title: str, token: str, *, client: httpx.Client | None = None) -> int | None:
    """Earliest year when the artist matches, else None (suggestions are in find_year_detailed)."""
    return find_year_detailed(artist, title, token, client=client).year
