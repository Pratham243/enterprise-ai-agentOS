"""arXiv Tool — real-time scientific literature retrieval.

Registered with the MCP registry so any agent can fetch scientific papers
from arXiv's open API by keyword, category, or author. Used by the
scientific research agent for automated experimentation pipelines
(retrieve relevant literature, extract abstracts, cite results).

Thin wrapper around the official ``arxiv`` Python library (PyPI: ``arxiv``),
which calls the public arXiv API — no API key required.
"""

from __future__ import annotations

import json
from typing import Any

try:
    import arxiv
    ARXIV_AVAILABLE = True
except ImportError:  # pragma: no cover
    ARXIV_AVAILABLE = False


class ArxivTool:
    """MCP-compatible arXiv literature retrieval tool."""

    name = "arxiv_search"
    description = (
        "Search arXiv.org for scientific papers by keyword, category, or author. "
        "Returns titles, abstracts, authors, publication dates, PDF URLs, and "
        "arXiv IDs. Used by the research agent for literature retrieval in "
        "automated experimentation and RAG pipelines on scientific corpora."
    )

    # Default results cap to prevent runaway downloads
    MAX_RESULTS = 20

    async def run(self, arguments: dict) -> str:
        """Execute an arXiv search.

        Arguments
        ---------
        query : str
            Search query. Supports arXiv's search syntax
            (e.g. ``"ti:quantum machine learning"``,
            ``"cat:quant-ph AND abs:variational"``).
        max_results : int, optional
            How many results to return (default 5, hard capped at 20).
        sort_by : str, optional
            One of ``"relevance"``, ``"lastUpdatedDate"``, ``"submittedDate"``.
        """
        if not ARXIV_AVAILABLE:
            return json.dumps({"error": "arxiv package not installed"})

        query = arguments.get("query", "").strip()
        if not query:
            return json.dumps({"error": "query is required"})

        max_results = min(
            int(arguments.get("max_results", 5)),
            self.MAX_RESULTS,
        )
        sort_by_raw = arguments.get("sort_by", "relevance").lower()
        sort_by = {
            "relevance":        arxiv.SortCriterion.Relevance,
            "lastupdateddate":  arxiv.SortCriterion.LastUpdatedDate,
            "submitteddate":    arxiv.SortCriterion.SubmittedDate,
        }.get(sort_by_raw, arxiv.SortCriterion.Relevance)

        try:
            search = arxiv.Search(
                query=query,
                max_results=max_results,
                sort_by=sort_by,
            )
            client = arxiv.Client(
                page_size=max_results,
                delay_seconds=3.0,
                num_retries=2,
            )

            papers: list[dict[str, Any]] = []
            for r in client.results(search):
                papers.append({
                    "arxiv_id": r.entry_id.rsplit("/", 1)[-1],
                    "title": r.title.strip().replace("\n", " "),
                    "authors": [a.name for a in r.authors],
                    "published": r.published.isoformat() if r.published else None,
                    "updated": r.updated.isoformat() if r.updated else None,
                    "primary_category": r.primary_category,
                    "categories": r.categories,
                    "summary": (r.summary or "").strip().replace("\n", " "),
                    "pdf_url": r.pdf_url,
                    "entry_url": r.entry_id,
                    "doi": r.doi,
                })

            return json.dumps({
                "query": query,
                "sort_by": sort_by_raw,
                "count": len(papers),
                "papers": papers,
            }, indent=2, default=str)

        except Exception as e:
            return json.dumps({"error": f"arXiv API error: {e}"})


def register_arxiv_tool(registry) -> None:
    """Register the arXiv search tool with the MCP registry."""
    from backend.app.mcp.registry import MCPToolDefinition
    tool = ArxivTool()
    registry.register(MCPToolDefinition(
        name=tool.name,
        description=tool.description,
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "arXiv search query (supports ti:, abs:, au:, cat:, AND/OR)",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Max papers to return (default 5, cap 20)",
                },
                "sort_by": {
                    "type": "string",
                    "enum": ["relevance", "lastUpdatedDate", "submittedDate"],
                    "description": "Sort order (default: relevance)",
                },
            },
            "required": ["query"],
        },
        handler=tool.run,
    ))
