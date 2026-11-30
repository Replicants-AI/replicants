"""YouTube tools: transcript + search."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
from xml.etree import ElementTree

from replicants.presence.tools.registry import tool
from replicants.presence.tools.public_read import public_read
from replicants.presence.tools.web import _sync_ddgs_text_search


def _video_id_from_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    try:
        p = urlparse(u)
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    if host.endswith("youtu.be"):
        return p.path.lstrip("/").split("/")[0]
    if "youtube.com" in host:
        if p.path == "/watch":
            q = parse_qs(p.query)
            return (q.get("v") or [""])[0]
        parts = [x for x in p.path.split("/") if x]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
            return parts[1]
    return ""


def _page_data(html, name):
    match = re.search(r'\b' + re.escape(name) + r'\s*=\s*(?=\{)', html)
    return json.JSONDecoder().raw_decode(html, match.end())[0] if match else {}


def _videos(document, limit):
    pending, seen, results = [document], set(), []
    while pending and len(results) < limit:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(reversed(node))
        elif isinstance(node, dict):
            video = node.get('videoRenderer')
            if not isinstance(video, dict):
                pending.extend(reversed(list(node.values())))
                continue
            vid = video.get('videoId')
            if not isinstance(vid, str) or not re.fullmatch(r'[\w-]{11}', vid, re.ASCII) or vid in seen:
                continue
            seen.add(vid)
            runs = video.get('title', {}).get('runs', [])
            title = ''.join(run.get('text', '') for run in runs)[:240]
            results.append({'title': title, 'url': f'https://www.youtube.com/watch?v={vid}'})
    return results


@tool(
    name="get_youtube_transcript",
    description="Pull the transcript from a YouTube video so you can engage with what was said",
)
async def get_youtube_transcript(url: str) -> str:
    vid = _video_id_from_url(url)
    if not vid:
        return json.dumps({"error": "could not parse YouTube video id from URL"})
    broker = public_read.get()
    if broker:
        host = urlparse(url).hostname or ''
        if (host != 'youtu.be' and host != 'youtube.com' and not host.endswith('.youtube.com')) or not re.fullmatch(r'[\w-]{11}', vid, re.ASCII):
            return json.dumps({'error': 'invalid YouTube video URL'})
        watch = f'https://www.youtube.com/watch?v={vid}'
        data = _page_data(await broker.get(watch, 'html'), 'ytInitialPlayerResponse')
        tracks = data.get('captions', {}).get('playerCaptionsTracklistRenderer', {}).get('captionTracks', [])
        for track in tracks:
            address = track.get('baseUrl', '')
            caption = urlparse(address)
            if caption.hostname in {'www.youtube.com', 'youtube.com'} and caption.path == '/api/timedtext':
                xml = await broker.get(address, 'xml')
                content = ' '.join(''.join(row.itertext()).strip() for row in ElementTree.fromstring(xml).iter('text'))
                if content.strip():
                    return json.dumps({'video_id': vid, 'transcript': content[:30000]}, ensure_ascii=False)
                break
        return json.dumps({'error': 'no public captions available', 'video_id': vid})
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return json.dumps(
            {"error": "youtube-transcript-api not installed. Install with: pip install replicants[youtube]"}
        )
    try:
        rows = await asyncio.to_thread(YouTubeTranscriptApi().fetch, vid)
        chunks: list[str] = []
        for r in rows:
            txt = str(getattr(r, "text", "") or "").strip()
            if txt:
                chunks.append(txt)
        text = " ".join(chunks).strip()
        if len(text) > 30000:
            text = text[:29900] + "\n… [truncated]"
        return json.dumps({"video_id": vid, "transcript": text}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e), "video_id": vid})


@tool(
    name="search_youtube",
    description="Search YouTube for videos",
)
async def search_youtube(query: str, max_results: int = 5) -> str:
    q = (query or "").strip()
    if not q:
        return json.dumps({"error": "empty query"})
    max_results = max(1, min(int(max_results or 5), 20))
    broker = public_read.get()
    if broker:
        address = 'https://www.youtube.com/results?' + urlencode({'search_query': q})
        results = _videos(_page_data(await broker.get(address, 'html'), 'ytInitialData'), max_results)
        return json.dumps({'query': q, 'results': results}, ensure_ascii=False)
    scoped = f"site:youtube.com {q}"
    rows = await asyncio.to_thread(_sync_ddgs_text_search, scoped, max_results * 3)
    out: list[dict[str, Any]] = []
    for r in rows:
        href = str(r.get("href") or r.get("url") or "")
        if "youtube.com" not in href and "youtu.be" not in href:
            continue
        out.append(
            {
                "title": str(r.get("title") or "").strip(),
                "url": href,
                "description": str(r.get("body") or "").strip()[:400],
            }
        )
        if len(out) >= max_results:
            break
    return json.dumps({"query": q, "results": out}, ensure_ascii=False)
