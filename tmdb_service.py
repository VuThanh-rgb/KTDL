"""TMDB poster lookup with SQLite URL cache.

This module does not download image files. It stores only poster URLs.
The cache is keyed by (dataset, movie_id), so MovieLens 100K and 1M
cannot accidentally share posters when their movie IDs overlap.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional

import requests

BASE_URL = "https://api.themoviedb.org/3"
IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w342"
DB_PATH = Path(__file__).resolve().parent / "app.db"
CACHE_TABLE = "poster_cache"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_poster_cache() -> None:
    """Create the poster URL cache table if it does not exist."""
    with _connect() as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {CACHE_TABLE} (
                dataset TEXT NOT NULL,
                movie_id TEXT NOT NULL,
                title TEXT NOT NULL,
                tmdb_id INTEGER,
                poster_url TEXT,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (dataset, movie_id)
            )
            """
        )


def _split_title(title: str) -> tuple[str, Optional[int]]:
    """Extract a trailing release year, e.g. 'Toy Story (1995)'."""
    text = str(title).strip()
    match = re.search(r"\((\d{4})\)\s*$", text)
    if not match:
        return text, None
    return text[:match.start()].strip(), int(match.group(1))


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def _search_movie(title: str, token: str) -> Optional[dict]:
    name, year = _split_title(title)

    headers = {
        "Authorization": f"Bearer {token}",
        "accept": "application/json",
    }
    params = {
        "query": name,
        "include_adult": "false",
        "language": "en-US",
    }
    if year is not None:
        params["year"] = year

    response = requests.get(
        f"{BASE_URL}/search/movie",
        headers=headers,
        params=params,
        timeout=15,
    )
    response.raise_for_status()
    results = response.json().get("results", [])

    if not results:
        return None

    target = _normalize(name)
    best_movie = None
    best_score = -1.0

    for movie in results:
        candidates = [
            movie.get("title") or "",
            movie.get("original_title") or "",
        ]
        name_score = max(
            (SequenceMatcher(None, target, _normalize(candidate)).ratio()
             for candidate in candidates),
            default=0.0,
        )

        release_date = movie.get("release_date") or ""
        result_year = None
        if len(release_date) >= 4 and release_date[:4].isdigit():
            result_year = int(release_date[:4])

        score = name_score
        if year is not None and result_year is not None:
            score += 0.10 if year == result_year else -0.20

        if score > best_score:
            best_score = score
            best_movie = movie

    # Avoid attaching a clearly unrelated film to a MovieLens title.
    if best_score < 0.82:
        return None

    return best_movie


def get_poster_url(
    dataset: str,
    movie_id: object,
    title: str,
    token: str,
) -> Optional[str]:
    """Return a cached or newly discovered TMDB poster URL.

    API/network errors are not cached, so a later rerun can retry.
    A genuine no-result/no-poster response is cached as not_found.
    """
    if not token:
        return None

    init_poster_cache()
    dataset_key = str(dataset)
    movie_key = str(movie_id)

    with _connect() as conn:
        cached = conn.execute(
            f"""
            SELECT poster_url, status
            FROM {CACHE_TABLE}
            WHERE dataset = ? AND movie_id = ?
            """,
            (dataset_key, movie_key),
        ).fetchone()

    if cached is not None:
        return cached[0]

    try:
        movie = _search_movie(title, token)
    except requests.RequestException:
        # Do not cache transient HTTP/network errors.
        return None
    except (ValueError, TypeError):
        return None

    tmdb_id = None
    poster_url = None
    status = "not_found"

    if movie:
        tmdb_id = movie.get("id")
        poster_path = movie.get("poster_path")
        if poster_path:
            poster_url = f"{IMAGE_BASE_URL}{poster_path}"
            status = "found"

    now = datetime.now(timezone.utc).isoformat()

    with _connect() as conn:
        conn.execute(
            f"""
            INSERT OR REPLACE INTO {CACHE_TABLE}
            (dataset, movie_id, title, tmdb_id, poster_url, status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dataset_key,
                movie_key,
                str(title),
                tmdb_id,
                poster_url,
                status,
                now,
            ),
        )

    return poster_url
