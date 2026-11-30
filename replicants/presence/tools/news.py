"""News search via DDGS."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urlencode
from xml.etree import ElementTree

from replicants.presence.tools.registry import tool
from replicants.presence.tools.public_read import public_read


def _sync_news(query: str, max_results: int) -> list[dict[str, Any]]:
    try:
        from ddgs import DDGS

        d = DDGS(timeout=25)
        return list(d.news(query, max_results=max_results))  # type: ignore[arg-type]
    except ImportError:
        try:
            from duckduckgo_search import DDGS as LegacyDDGS

            with LegacyDDGS() as d:
                return list(d.news(query, max_results=max_results))
        except Exception:
            return []
    except Exception:
        return []


@tool(
    name="get_news",
    description="Check recent news, optionally on a specific topic",
)
async def get_news(topic: str = "") -> str:
    q = (topic or "").strip() or "top news"
    broker = public_read.get()
    if broker:
        query = {'hl': 'en-US', 'gl': 'US', 'ceid': 'US:en'}
        feed = 'https://news.google.com/rss'
        if topic.strip():
            feed += '/search'
            query['q'] = q
        xml = await broker.get(f'{feed}?{urlencode(query)}', 'xml')
        rows = [{'title': row.findtext('title'), 'source': row.findtext('source'),
                 'date': row.findtext('pubDate'), 'url': row.findtext('link')}
                for row in ElementTree.fromstring(xml).iterfind('./channel/item')][:10]
    else:
        rows = await asyncio.to_thread(_sync_news, q, 10)
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "headline": str(r.get("title") or ""),
                "source": str(r.get("source") or ""),
                "date": str(r.get("date") or ""),
                "url": str(r.get("url") or ""),
                "summary": str(r.get("body") or "")[:280],
            }
        )
    return json.dumps({"topic": topic or "", "results": out}, ensure_ascii=False)
