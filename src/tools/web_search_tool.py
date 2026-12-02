"""Web search tool using Tavily (when configured) or DuckDuckGo."""

from __future__ import annotations

import os

from langchain_core.tools import tool
from pydantic import BaseModel, Field


class WebSearchInput(BaseModel):
    query: str = Field(
        ...,
        description="Search query for recent events, live web information, documentation, or news.",
    )
    max_results: int = Field(
        default=5,
        description="Maximum number of web search results to return (clamped to 1-8).",
    )


def _search_tavily(query: str, max_results: int, api_key: str) -> str:
    from tavily import TavilyClient

    client = TavilyClient(api_key=api_key)
    response = client.search(query=query, max_results=max_results, search_depth="basic")
    results = response.get("results", [])
    if not results:
        return f"No web results found for '{query}'."

    lines = []
    for idx, item in enumerate(results, start=1):
        title = item.get("title", "Untitled")
        url = item.get("url", "")
        content = item.get("content", "").strip()
        lines.append(f"[{idx}] {title}\nURL: {url}\nSnippet: {content}")
    return "\n\n".join(lines)


def _search_duckduckgo(query: str, max_results: int) -> str:
    from duckduckgo_search import DDGS

    with DDGS() as ddgs:
        results = list(ddgs.text(query, max_results=max_results))
    if not results:
        return f"No web results found for '{query}'."

    lines = []
    for idx, item in enumerate(results, start=1):
        title = item.get("title", "Untitled")
        href = item.get("href", "")
        body = item.get("body", "").strip()
        lines.append(f"[{idx}] {title}\nURL: {href}\nSnippet: {body}")
    return "\n\n".join(lines)


@tool("web_search", args_schema=WebSearchInput)
def web_search(query: str, max_results: int = 5) -> str:
    """Search the live web for up-to-date news, recent releases, and external facts."""
    max_results = max(1, min(int(max_results), 8))
    tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
    try:
        if tavily_key:
            return _search_tavily(query=query, max_results=max_results, api_key=tavily_key)
        return _search_duckduckgo(query=query, max_results=max_results)
    except Exception as exc:
        if tavily_key:
            try:
                return _search_duckduckgo(query=query, max_results=max_results)
            except Exception as ddg_exc:
                return f"Web search failed: Tavily ({exc}); DuckDuckGo ({ddg_exc})"
        return f"Web search failed for '{query}': {exc}"
