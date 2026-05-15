#!/usr/bin/env python3
"""
Smart Debugging Agent — MCP Server

Tools exposed:
  1. search_stackoverflow  — searches Stack Overflow via their API
  2. search_github_issues  — searches GitHub issues for a repo/keyword
  3. fetch_page            — fetches and strips a URL to readable text
  4. save_debug_session    — persists a debug result to a local JSON file
"""

import json
import re
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx
from mcp.server.fastmcp import FastMCP

BASE_DIR   = Path(__file__).parent
DATA_FILE  = BASE_DIR / "data" / "sessions.json"

mcp = FastMCP("debug-agent-server")


# ── helpers ───────────────────────────────────────────────────────────────────

def _strip_html(raw: str, limit: int = 5000) -> str:
    raw = re.sub(r"<script[\s\S]*?</script>", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"<style[\s\S]*?</style>",   "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = re.sub(r"\s{2,}", " ", raw).strip()
    return raw[:limit]


def _load_sessions() -> dict:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not DATA_FILE.exists():
        return {}
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_sessions(data: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── Tool 1: search_stackoverflow ─────────────────────────────────────────────

@mcp.tool()
async def search_stackoverflow(
    query: str,
    tagged: Optional[str] = None,
    page_size: int = 5,
) -> str:
    """
    Search Stack Overflow for questions matching the query.

    Args:
        query:     The search query string (error message or keywords).
        tagged:    Optional tag filter e.g. 'python' or 'javascript'.
        page_size: Number of results to return (default 5, max 10).
    """
    page_size = min(page_size, 10)
    # Trim query to avoid 400s from overly long intitle strings
    trimmed_query = query[:100]
    params = {
        "order":    "desc",
        "sort":     "relevance",
        "q":        trimmed_query,   # use 'q' (full-text) instead of 'intitle'
        "site":     "stackoverflow",
        "pagesize": page_size,
    }
    if tagged:
        params["tagged"] = tagged

    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode(params)

    async with httpx.AsyncClient(timeout=12.0) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        except httpx.TimeoutException:
            return json.dumps({"error": "Stack Overflow API timed out."})
        except httpx.HTTPStatusError as exc:
            return json.dumps({"error": f"HTTP {exc.response.status_code}: {exc.response.text[:300]}"})
        except Exception as exc:
            return json.dumps({"error": str(exc)})

    items = data.get("items", [])
    results = []
    for item in items:
        results.append({
            "title":        item.get("title", ""),
            "link":         item.get("link", ""),
            "score":        item.get("score", 0),
            "answer_count": item.get("answer_count", 0),
            "is_answered":  item.get("is_answered", False),
            "tags":         item.get("tags", []),
            "creation_date": datetime.fromtimestamp(
                item.get("creation_date", 0), tz=timezone.utc
            ).strftime("%Y-%m-%d"),
        })

    return json.dumps({"query": query, "results": results}, indent=2)


# ── Tool 2: search_github_issues ─────────────────────────────────────────────

@mcp.tool()
async def search_github_issues(
    query: str,
    language: Optional[str] = None,
    max_results: int = 5,
) -> str:
    """
    Search GitHub issues for a given error or keyword.

    Args:
        query:       Error message or keyword to search for.
        language:    Optional language filter e.g. 'python'.
        max_results: Number of results (default 5, max 10).
    """
    max_results = min(max_results, 10)
    q = f"{query} is:issue"
    if language:
        q += f" language:{language}"

    params = {"q": q, "sort": "relevance", "per_page": max_results}
    url = "https://api.github.com/search/issues?" + urllib.parse.urlencode(params)

    async with httpx.AsyncClient(
        headers={
            "Accept":     "application/vnd.github+json",
            "User-Agent": "DebugAgentMCP/1.0",
        },
        timeout=12.0,
    ) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
        except httpx.TimeoutException:
            return json.dumps({"error": "GitHub API timed out."})
        except Exception as exc:
            return json.dumps({"error": str(exc)})

    items = data.get("items", [])
    results = []
    for item in items:
        results.append({
            "title":      item.get("title", ""),
            "url":        item.get("html_url", ""),
            "state":      item.get("state", ""),
            "score":      item.get("score", 0),
            "created_at": item.get("created_at", "")[:10],
            "body_preview": (item.get("body") or "")[:300],
        })

    return json.dumps({"query": query, "results": results}, indent=2)


# ── Tool 3: fetch_page ────────────────────────────────────────────────────────

@mcp.tool()
async def fetch_page(url: str, char_limit: int = 5000) -> str:
    """
    Fetch a web page and return its readable text content (HTML stripped).

    Args:
        url:        Full URL to fetch.
        char_limit: Maximum characters to return (default 5000).
    """
    async with httpx.AsyncClient(
        headers={"User-Agent": "DebugAgentMCP/1.0"},
        timeout=15.0,
        follow_redirects=True,
    ) as client:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
        except httpx.TimeoutException:
            return json.dumps({"error": f"Timed out fetching: {url}"})
        except Exception as exc:
            return json.dumps({"error": str(exc), "url": url})

    content_type = resp.headers.get("content-type", "")
    if "json" in content_type:
        text = json.dumps(resp.json(), indent=2)[: char_limit]
    else:
        text = _strip_html(resp.text, limit=char_limit)

    return json.dumps({
        "url":       url,
        "content":   text,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2)


# ── Tool 4: save_debug_session ────────────────────────────────────────────────

@mcp.tool()
def save_debug_session(
    session_id:     str,
    error_message:  str,
    classification: str,
    root_cause:     str,
    fixes:          list,
    what_to_try:    str,
) -> str:
    """
    Persist a completed debug session to local storage for later review.

    Args:
        session_id:     Unique identifier for this debug session.
        error_message:  The original error message from the user.
        classification: Classified error type.
        root_cause:     Root cause explanation.
        fixes:          List of fix dicts with title, steps, source, confidence.
        what_to_try:    Top recommendation.
    """
    sessions = _load_sessions()
    sessions[session_id] = {
        "error_message":  error_message,
        "classification": classification,
        "root_cause":     root_cause,
        "fixes":          fixes,
        "what_to_try":    what_to_try,
        "saved_at":       datetime.now(timezone.utc).isoformat(),
    }
    _save_sessions(sessions)
    return json.dumps({"ok": True, "session_id": session_id, "saved_at": sessions[session_id]["saved_at"]})


# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("Debug Agent MCP Server running on stdio.", file=sys.stderr)
    mcp.run(transport="stdio")
