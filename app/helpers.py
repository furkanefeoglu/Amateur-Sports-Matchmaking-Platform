"""Small helpers shared by the route files."""
import unicodedata

from flask import request

PAGE_SIZE = 20  # rows per page (NFR-09)
# letters and symbols that are drawn as an empty space
EMPTY_LETTERS = set("\u115f\u1160\u2800\u3164\uffa0")


def paging(total, arg="page"):
    """(page, number of pages, OFFSET) for the page number in the address. A number after the end becomes
    the last page, so it can neither overflow nor show an empty list."""
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(max(request.args.get(arg, 1, type=int), 1), pages)
    return page, pages, (page - 1) * PAGE_SIZE


def is_blank(text):
    """True if nothing can be seen: only spaces, control characters, zero-width characters or lone accents."""
    return all(ch in EMPTY_LETTERS or unicodedata.category(ch)[0] in "CZM" for ch in text or "")


def money(amount):
    """₺72,450.00"""
    return f"₺{amount:,.2f}"
