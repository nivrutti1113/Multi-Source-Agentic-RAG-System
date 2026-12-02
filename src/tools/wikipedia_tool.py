"""Wikipedia lookup tool for encyclopedic and historical knowledge."""

from __future__ import annotations

import wikipedia
from langchain_core.tools import tool
from pydantic import BaseModel, Field


class WikipediaInput(BaseModel):
    query: str = Field(
        ...,
        description="Topic, person, concept, or entity name to look up on Wikipedia.",
    )
    sentences: int = Field(
        default=5,
        description="Number of summary sentences to return (clamped to 1-12).",
    )


@tool("wikipedia_search", args_schema=WikipediaInput)
def wikipedia_search(query: str, sentences: int = 5) -> str:
    """Look up background concepts, definitions, biographies, and encyclopedic knowledge on Wikipedia."""
    sentences = max(1, min(int(sentences), 12))
    try:
        wikipedia.set_lang("en")
        search_results = wikipedia.search(query, results=3)
        if not search_results:
            return f"No Wikipedia articles found for '{query}'."

        top_title = search_results[0]
        try:
            page = wikipedia.page(top_title, auto_suggest=False)
            summary = wikipedia.summary(top_title, sentences=sentences, auto_suggest=False)
            return f"Title: {page.title}\nURL: {page.url}\nSummary: {summary}"
        except wikipedia.DisambiguationError as disambig:
            options = ", ".join(disambig.options[:5])
            first_option = disambig.options[0]
            page = wikipedia.page(first_option, auto_suggest=False)
            summary = wikipedia.summary(first_option, sentences=sentences, auto_suggest=False)
            return (
                f"Title: {page.title} (disambiguated from: {options})\n"
                f"URL: {page.url}\nSummary: {summary}"
            )
    except wikipedia.PageError:
        return f"Wikipedia page not found for '{query}'."
    except Exception as exc:
        return f"Wikipedia lookup failed for '{query}': {exc}"
