"""A pitch for a company that somebody names: what it says about itself on its own pages.

For the demonstration page (``redflag.demo``), and no part of ``./run``: the challenge
hands a run its story. Here the story is made first. The company's own pages are found
with the search provider, read with the fetch helper, and an analyst model writes down
the claims they make, each with the page it stands on. Nothing is altered and nothing
is added: what comes out is what the company says, to be checked like any pitch.

A company's own pages are the right source for this and for nothing else: a run never
cites them (brief 6.4).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from redflag import prompts
from redflag.interfaces import FetchedPage, SearchResult
from redflag.models import ModelRequest, Models
from redflag.target import TargetProfile

#: What is searched for to find the company's own pages. ``{name}`` is the company.
QUERIES = (
    "{name}",
    "{name} about us company facts and figures",
    "{name} \N{LATIN SMALL LETTER U WITH DIAERESIS}ber uns Unternehmen Zahlen und Fakten",
    "{name} press releases customers revenue employees",
)
#: How many pages are read, and how much of each is shown to the model.
MAX_PAGES = 5
PAGE_CHARS = 9000
MAX_STATEMENTS = 12
TIMEOUT_S = 120.0

SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["company", "statements"],
    "properties": {
        "company": {"type": "string"},
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "url"],
                "properties": {"text": {"type": "string"}, "url": {"type": "string"}},
            },
        },
    },
}


class PitchError(Exception):
    """No pitch could be written, and why, in a sentence for the person who asked."""


@dataclass(frozen=True, slots=True)
class Statement:
    text: str
    #: The page of the company on which the claim stands.
    url: str


@dataclass(frozen=True, slots=True)
class Pitch:
    company: str
    statements: tuple[Statement, ...]
    #: The pages that were read.
    pages: tuple[str, ...]


def slug_of(name: str) -> str:
    """A name for the story file of ``name``: ``demo-`` and its letters and digits."""
    words = re.findall(r"[a-z0-9]+", name.casefold())
    return "demo-" + ("-".join(words)[:40].strip("-") or "company")


def own_pages(
    name: str, search: Callable[[str], Sequence[SearchResult]], *, limit: int = MAX_PAGES
) -> list[str]:
    """The addresses of the company's own pages among what a search for it finds."""
    profile = TargetProfile(name)
    found: list[str] = []
    for query in QUERIES:
        for result in search(query.format(name=name)):
            if profile.is_own(result.url) and result.url not in found:
                found.append(result.url)
        if len(found) >= limit:
            break
    return found[:limit]


def collect(
    name: str,
    *,
    search: Callable[[str], Sequence[SearchResult]],
    fetch: Callable[[str], FetchedPage],
    models: Models,
    site: str = "",
) -> Pitch:
    """The pitch of the company called ``name``. Raises ``PitchError`` when there is none.

    ``site`` is an address of the company's own, where the person who asks knows it; it
    is read first, and the search adds what it finds.
    """
    name = " ".join(name.split())
    if not name:
        raise PitchError("No company was named.")
    addresses = [site.strip()] if site.strip() else []
    addresses += [url for url in own_pages(name, search) if url not in addresses]
    if not addresses:
        raise PitchError(
            f"No page of {name}'s own was found. Give the address of its website as well."
        )
    read: list[FetchedPage] = []
    for url in addresses[:MAX_PAGES]:
        page = fetch(url)
        if page.ok and page.text.strip():
            read.append(page)
    if not read:
        raise PitchError(f"None of the {len(addresses)} pages of {name} could be read.")
    prompt = prompts.load("pitch")
    shown = "\n\n".join(f"Page address: {page.url}\n{page.text[:PAGE_CHARS]}" for page in read)
    answer = models.ask(
        ModelRequest(
            role=prompt.model_role,
            label="pitch",
            system=prompt.system,
            user=prompt.render(name=name, pages=shown),
            schema=SCHEMA,
            timeout_s=TIMEOUT_S,
        )
    ).data
    statements = _statements(answer.get("statements"), name)
    if not statements:
        raise PitchError(f"The pages of {name} make no claim that can be checked.")
    return Pitch(name, statements, tuple(page.url for page in read))


def _statements(raw: object, name: str) -> tuple[Statement, ...]:
    """What the model returned, as statements: no empty one, none twice, the company
    called "Target" also where the model wrote its name."""
    statements: list[Statement] = []
    seen: set[str] = set()
    names = re.compile(r"(?<![^\W_])" + re.escape(name) + r"(?![^\W_])", re.IGNORECASE)
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        text = names.sub("Target", " ".join(str(item.get("text") or "").split()))
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        statements.append(Statement(text, str(item.get("url") or "")))
    return tuple(statements[:MAX_STATEMENTS])


def story_of(pitch: Pitch, story_id: str) -> dict[str, object]:
    """The pitch as a story file that ``./run`` reads."""
    return {
        "notice": (
            "For a demonstration. These sentences restate what the company says about "
            "itself on its own pages; nothing is altered. Private repository only."
        ),
        "story_id": story_id,
        "company": pitch.company,
        "sentences": [
            {"id": f"S{number}", "text": statement.text}
            for number, statement in enumerate(pitch.statements, start=1)
        ],
    }
