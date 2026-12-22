"""The no-direction call's answer (Section 3.22, the capture rule; owner, 10 Nov 2026: "ONE call decides what the
plate is and analyzes it as that").

With both functions on, an ambas camera's plate that showed no direction (the middle of a side, a plate set down
from above, movement at both ends) is not typed by its side. ONE prompt, prompt_sin_direccion_v1.txt, asks the
model what the plate is and to analyze it as that, in the same call. Its file prefix belongs to no lane, so no
Perillas selector ever lists it. Its answer is ONE of three forms, told apart by the check's field:

  chequeo merma or duda_merma            merma's sealed shape (dish, leftovers, confidence)
  chequeo emplatado or duda_emplatado    emplatado's sealed shape (dish, score, pass, issues, flags)
  chequeo no_es_plato                    nothing else

read() turns the model's text into a Lectura: the type the model chose, the check's word and the answer in that
type's own shape. An answer whose word is missing or unknown is read by the keys it carries, as a duda of that type
(never as a sure answer); one that fits no shape is unreadable. Pure: no file is read here except by prompt(), no
database, no model call. The worker decides what to do with a Lectura.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from brain.validator import chequeo, lado
from brain.validator.models import (
    PRESENTATION_FLAG_NOT_FRESH,
    PROMPTS_DIR,
    LLMResponse,
    PresentationResponse,
    load_prompt,
    prompt_version_of,
)

PROMPT_FILE = PROMPTS_DIR / "prompt_sin_direccion_v1.txt"
PROMPT_VERSION = prompt_version_of(PROMPT_FILE)

_FENCE_RE = re.compile("`" * 3 + "[a-zA-Z]*")   # a code fence the model may wrap its JSON in
_MERMA_WORDS = (chequeo.MERMA, chequeo.DUDA_MERMA)
_EMPLATADO_WORDS = (chequeo.EMPLATADO, chequeo.DUDA_EMPLATADO)


@dataclass(frozen=True)
class Lectura:
    """What the no-direction call said. tipo: the record type the model chose ("return" or "outgoing"); None when
    there is no plate of food or nothing readable. chequeo: one of chequeo.NO_DIRECTION; None when unreadable.
    Exactly one of merma / emplatado is set when tipo is."""

    tipo: str | None = None
    chequeo: str | None = None
    merma: LLMResponse | None = None
    emplatado: PresentationResponse | None = None
    repaired: bool = False        # fences or prose had to be stripped around the JSON

    @property
    def readable(self) -> bool:
        return self.chequeo is not None

    @property
    def sure(self) -> bool:
        """True when the model was sure of the type: a normal plate of that type, never a dudosa."""
        return self.chequeo in (chequeo.MERMA, chequeo.EMPLATADO)


def prompt() -> str:
    """The no-direction prompt's text (read per job, like every prompt)."""
    return load_prompt(PROMPT_FILE)


def _object(text: str) -> tuple[dict[str, Any] | None, bool]:
    """(the JSON object in the text, whether a strip was needed); (None, False) when there is none."""
    for candidate, stripped in ((text.strip(), False), (_strip(text), True)):
        if candidate is None:
            continue
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            return data, stripped
    return None, False


def _strip(text: str) -> str | None:
    cleaned = _FENCE_RE.sub("", text)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    inner = cleaned[start : end + 1].strip()
    return inner if inner != text.strip() else None


def _as_merma(data: dict[str, Any], word: str, repaired: bool) -> Lectura | None:
    try:
        answer = LLMResponse.model_validate(data)
    except ValidationError:
        return None
    return Lectura(tipo=lado.MERMA, chequeo=word, merma=answer, repaired=repaired)


def _as_emplatado(data: dict[str, Any], word: str, repaired: bool) -> Lectura | None:
    try:
        answer = PresentationResponse.model_validate(data)
    except ValidationError:
        return None
    if PRESENTATION_FLAG_NOT_FRESH in answer.flags:
        word = chequeo.DUDA_EMPLATADO      # "emplatado" that looks eaten: the model contradicted itself, a person decides
    return Lectura(tipo=lado.EMPLATADO, chequeo=word, emplatado=answer, repaired=repaired)


def read(text: str) -> Lectura:
    """The model's raw text as a Lectura. Never raises: an answer that fits nothing is Lectura() (unreadable)."""
    data, repaired = _object(text)
    if data is None:
        return Lectura()
    word = chequeo.normalize(data.get("chequeo"), chequeo.NO_DIRECTION)
    if word == chequeo.NO_PLATO:
        return Lectura(chequeo=chequeo.NO_PLATO, repaired=repaired)
    if word in _MERMA_WORDS:
        order = ((_as_merma, word), (_as_emplatado, chequeo.DUDA_EMPLATADO))
    elif word in _EMPLATADO_WORDS:
        order = ((_as_emplatado, word), (_as_merma, chequeo.DUDA_MERMA))
    elif "leftovers" in data:              # no word, or one nobody defined: read by its keys, as a duda
        order = ((_as_merma, chequeo.DUDA_MERMA), (_as_emplatado, chequeo.DUDA_EMPLATADO))
    else:
        order = ((_as_emplatado, chequeo.DUDA_EMPLATADO), (_as_merma, chequeo.DUDA_MERMA))
    for shape, as_word in order:
        found = shape(data, as_word, repaired)
        if found is not None:
            return found
    return Lectura()
