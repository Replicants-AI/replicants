"""Bounded PDF extraction inside the offline Room reader process."""
from __future__ import annotations

import base64
from io import BytesIO

MAX_REQUEST_BYTES = 1_400_000
MAX_PDF_BYTES = 1_000_000
MAX_PAGES = 20
MAX_TEXT = 4000


def extract_pdf(request):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    data = base64.b64decode(request['bytes'], validate=True)
    if len(data) > MAX_PDF_BYTES or not data.startswith(b'%PDF-'):
        raise ValueError('invalid_pdf')
    try:
        with BytesIO(data) as stream:
            document = PdfReader(stream, strict=True)
            if document.is_encrypted:
                raise ValueError('protected_pdf')
            text, read = '', []
            for number in selected_pages(request.get('pages', ''), len(document.pages)):
                page = document.pages[number - 1].extract_text().strip()
                read.append(number)
                text += f'\n[Page {number}]\n{page[:MAX_TEXT]}'
                if len(text) >= MAX_TEXT:
                    break
    except PdfReadError as exc:
        raise ValueError('invalid_pdf') from exc
    if not read:
        raise ValueError('invalid_pdf_pages')
    return {'ok': True, 'pages': read, 'text': text.strip()[:MAX_TEXT]}


def selected_pages(pages, page_count):
    pages = pages.strip()
    if not pages:
        return range(1, min(page_count, MAX_PAGES) + 1)
    selected = set()
    for selection in pages.split(','):
        start, _, end = selection.strip().partition('-')
        first = int(start)
        last = min(int(end or start), page_count, first + MAX_PAGES - 1)
        if first >= 1:
            selected.update(range(first, last + 1))
    return sorted(selected)[:MAX_PAGES]
