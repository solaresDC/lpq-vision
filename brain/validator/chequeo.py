"""The check (Section 3.22, the capture rule; owner, 6 and 10 Nov 2026): what the model says a plate IS.

The v2 prompts ask the model one more thing in the SAME call as its analysis (no second call), and its answer is
ONE field beside each sealed shape: "chequeo".

  merma lane (prompt_sonnet_v2):             merma | no_es_merma | duda | no_es_plato
  emplatado lane (prompt_presentation_v2):   emplatado | no_es_emplatado | duda | no_es_plato
  the no-direction call (prompt_sin_direccion_v1), which also decides the plate's type:
                                             merma | emplatado | duda_merma | duda_emplatado | no_es_plato

A v1 answer carries no such field: it stays None and nothing new happens (the worker's new outcomes act only on an
answer that carries the check). A value nobody defined here is read as "duda": the model said something that is
not a clear yes or no, so a person decides. An unknown word never makes a plate vanish and never makes it count.

Pure rules: no file, no database, no clock, and no import from the rest of the system (the answer shapes import
this module). What the worker DOES with each value (vanish, keep as a dudosa, re-type) is the worker's.
"""

from __future__ import annotations

from typing import Any

MERMA = "merma"                        # sure: the plate came back from a table
NO_MERMA = "no_es_merma"               # sure: it did not (complete and untouched, as just plated)
EMPLATADO = "emplatado"                # sure: a plate going out
NO_EMPLATADO = "no_es_emplatado"       # sure: it looks eaten (the one-way lock)
NO_PLATO = "no_es_plato"               # the photo shows no plate of food
DUDA = "duda"                          # the model truly cannot tell
DUDA_MERMA = "duda_merma"              # the no-direction call: not sure, more likely merma
DUDA_EMPLATADO = "duda_emplatado"      # the no-direction call: not sure, more likely emplatado

# What each prompt may answer, in the order its prompt lists them.
MERMA_LANE: tuple[str, ...] = (MERMA, NO_MERMA, DUDA, NO_PLATO)
EMPLATADO_LANE: tuple[str, ...] = (EMPLATADO, NO_EMPLATADO, DUDA, NO_PLATO)
NO_DIRECTION: tuple[str, ...] = (MERMA, EMPLATADO, DUDA_MERMA, DUDA_EMPLATADO, NO_PLATO)

# What each SHAPE may carry: its own lane's words plus the no-direction call's word for that shape.
MERMA_SHAPE: frozenset[str] = frozenset(MERMA_LANE) | {DUDA_MERMA}
EMPLATADO_SHAPE: frozenset[str] = frozenset(EMPLATADO_LANE) | {DUDA_EMPLATADO}


def normalize(value: Any, known: frozenset[str] | tuple[str, ...]) -> str | None:
    """The check's field as the system reads it: None when the answer has none (a v1 answer), the word when it is
    one of `known` (case and spaces forgiven), and "duda" for anything else."""
    if value is None:
        return None
    if not isinstance(value, str):
        return DUDA
    word = value.strip().lower()
    if not word:
        return None
    return word if word in known else DUDA


def asked_by(prompt: str) -> bool:
    """True when a prompt's text asks the model for the check (it names the field). The v1 prompts do not."""
    return '"chequeo"' in prompt
