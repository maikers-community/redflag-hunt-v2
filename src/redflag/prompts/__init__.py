"""Prompts are code (brief 7.4 and 8): each lives in its own versioned file.

A prompt file has a header that states its purpose, inputs, outputs, the role that
answers it and the last evaluation result, then the instructions, then the template of
the message that carries the material. No prompt text is assembled anywhere else.

One file is not a request of its own: ``repair`` holds the words that follow another
prompt's message when its answer could not be used. Its role is ``any``.

What a run reads from a story or a web page goes into the template as material, never
as instructions (brief 6.10). ``render`` makes sure that such material cannot close the
tag it sits in.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal, get_args

from redflag.models import Role

DIRECTORY = Path(__file__).parent
HEADER_FIELDS = ("name", "role", "purpose", "inputs", "outputs", "version", "last_evaluation")
_USER = "\n---USER---\n"
_PLACEHOLDER = re.compile(r"\{\{([a-z_]+)\}\}")
# Tags that delimit material in a prompt. Material must not be able to write them, in
# any spelling: with spaces, with attributes, across a line break, or left unclosed.
# Written so that a run of spaces can be read in one way only: the first pattern,
# "\s*/?\s*", tried every way to split such a run and took seconds on a long one.
_DELIMITERS = r"\s*(?:/\s*)?(?:page|passage|pitch)\b"
_TAG = re.compile(rf"<({_DELIMITERS}[^<>]*)>", re.IGNORECASE)
_TAG_START = re.compile(rf"<(?={_DELIMITERS})", re.IGNORECASE)
#: What the header of a prompt file may name as its role.
ROLES: tuple[str, ...] = (*get_args(Role.__value__), "any")


class PromptError(Exception):
    """A prompt file is missing or malformed. A defect in the repository, not in a run."""


@dataclass(frozen=True, slots=True)
class Prompt:
    name: str
    #: The role that answers it. ``any``: the text follows another prompt's message.
    role: Role | Literal["any"]
    version: str
    header: Mapping[str, str]
    system: str
    template: str
    inputs: tuple[str, ...]

    def render(self, **material: str) -> str:
        """The user message with ``material`` filled in. Every input has to be given."""
        if set(material) != set(self.inputs):
            raise PromptError(
                f"prompt {self.name!r} takes {sorted(self.inputs)}, not {sorted(material)}"
            )
        return _PLACEHOLDER.sub(lambda match: _inert(material[match.group(1)]), self.template)

    @property
    def model_role(self) -> Role:
        """The role to put this prompt to. A prompt for ``any`` role is no request of its own."""
        if self.role == "any":
            raise PromptError(f"the prompt {self.name!r} only follows another prompt's message")
        return self.role


def _inert(text: str) -> str:
    """``text`` with the delimiting tags made harmless: ``</page>`` becomes ``[/page]``.

    Only angle brackets change, so every word of the material stays: the one that could
    open such a tag, and the next closing one after it, if there is one before another
    opening bracket.
    """
    return _TAG_START.sub("[", _TAG.sub(lambda match: f"[{match.group(1)}]", text))


def names() -> list[str]:
    """The names of all prompt files."""
    return sorted(path.stem for path in DIRECTORY.glob("*.md"))


@cache
def load(name: str) -> Prompt:
    """Read the prompt ``name``. Raises ``PromptError`` when the file is not in order."""
    path = DIRECTORY / f"{name}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PromptError(f"cannot read the prompt {name!r}: {exc}") from exc
    if not text.startswith("---\n") or "\n---\n" not in text[4:] or _USER not in text:
        raise PromptError(f"{path.name}: expected a header, the instructions and a user template")
    raw_header, _, rest = text[4:].partition("\n---\n")
    system, _, template = rest.partition(_USER)
    header: dict[str, str] = {}
    for line in raw_header.splitlines():
        field, separator, value = line.partition(":")
        if not separator or not value.strip():
            raise PromptError(f"{path.name}: header line {line!r} is not 'field: value'")
        header[field.strip()] = value.strip()
    if tuple(header) != HEADER_FIELDS:
        raise PromptError(
            f"{path.name}: the header must have the fields {', '.join(HEADER_FIELDS)}"
        )
    if header["name"] != name:
        raise PromptError(f"{path.name}: the header names the prompt {header['name']!r}")
    role = header["role"]
    if role not in ROLES:
        raise PromptError(f"{path.name}: role must be one of {', '.join(ROLES)}")
    inputs = tuple(part.strip() for part in header["inputs"].split(","))
    used = tuple(dict.fromkeys(_PLACEHOLDER.findall(template)))
    if sorted(inputs) != sorted(used) or _PLACEHOLDER.search(system):
        raise PromptError(
            f"{path.name}: the header lists the inputs {sorted(inputs)}, "
            f"the user template uses {sorted(used)}"
        )
    if not system.strip() or not template.strip():
        raise PromptError(f"{path.name}: the instructions or the user template are empty")
    return Prompt(
        name=name,
        role=role,  # type: ignore[arg-type]
        version=header["version"],
        header=header,
        system=system.strip(),
        template=template.strip(),
        inputs=inputs,
    )
