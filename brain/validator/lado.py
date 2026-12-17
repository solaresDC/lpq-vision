"""The capture rule: who decides a plate's type (Section 3.22; owner, 10 Nov 2026: "the server decides; the phone
and the Pi only send pictures").

A camera's page reports only the SIDE its plate came in from, named by the picture's own edges: "top", "bottom",
"left", "right", a corner such as "top-left", or "none" when no direction was seen. upload_burst asks this module
what the plate is, from the site's functions and the camera's role and calibration as config.yaml holds them at that
moment, so a change of role or calibration applies at the very next plate.

One function on: every plate is that function's. No role, no calibration, no side (owner, 6 Nov).
Both on: a regreso camera's plates are merma and a salida camera's emplatado. An ambas camera goes by its two zones
(owner, 1 Dec): the kitchen zone is the kitchen edge plus the kitchen half of each side, the restaurant zone the
opposite edge plus the restaurant half of each side, and a corner belongs to its zone. With no direction (the middle
of a side, a plate set down from above) the plate goes to the merma lane WITH direction_dudosa, as before this rule:
the one call that decides it arrives with the v2 prompts. An ambas camera WITHOUT its calibration records nothing:
its plate is refused, never stored and never billed.

Pure rules: no file, no database, no clock. Nothing here writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import get_args

from brain.validator.models import CameraConfig, EntrySide, Funciones

SIDES: tuple[str, ...] = get_args(EntrySide)
OPPOSITE = {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}

MERMA, EMPLATADO = "return", "outgoing"           # the two record types
KITCHEN, RESTAURANT = "kitchen", "restaurant"     # an ambas camera's two zones

# How a plate's type was decided. It stays on the plate (capture.decided_by), so a later screen can say what happened.
BY_FUNCTION = "function"      # the site's only function
BY_ROLE = "role"              # a regreso or a salida camera
BY_ZONE = "zone"              # an ambas camera's zone
BY_NONE = "none"              # an ambas camera saw no direction


@dataclass(frozen=True)
class Decision:
    record_type: str | None       # None only when the plate is refused
    direction_dudosa: bool        # no direction was seen
    decided_by: str | None
    refused: bool = False         # an ambas camera without its calibration: it records nothing


def zone_of(side: str | None, kitchen_edge: str) -> str | None:
    """The zone a reported side belongs to on a camera whose kitchen is at `kitchen_edge`; None means no direction.
    A side that names the kitchen edge, alone or in a corner, is the kitchen zone; one that names the opposite edge is
    the restaurant zone. So each side edge is split in two halves, and its middle has no direction."""
    if not side or side == "none":
        return None
    parts = side.split("-")
    if kitchen_edge in parts:
        return KITCHEN
    if OPPOSITE[kitchen_edge] in parts:
        return RESTAURANT
    return None


def zone_of_old_page(record_type: str | None, dudosa: bool) -> str | None:
    """A page loaded before this rule decides on the phone and sends its type: it is read AS the side that page saw
    (outgoing = the kitchen's edge, return = the opposite one, direction_dudosa = no direction)."""
    if dudosa or record_type not in (MERMA, EMPLATADO):
        return None
    return KITCHEN if record_type == EMPLATADO else RESTAURANT


def needs_calibration(funciones: Funciones, cam: CameraConfig) -> bool:
    """True for the one camera that records nothing: ambas, with both functions on, without its borde-cocina."""
    return bool(funciones.merma and funciones.presentacion and cam.role == "both" and cam.kitchen_edge is None)


def decide(
    funciones: Funciones,
    cam: CameraConfig,
    *,
    side: str | None = None,
    record_type: str | None = None,
    dudosa: bool = False,
) -> Decision:
    """What a camera's plate is. `side` is what a page of this rule reports; `record_type` and `dudosa` are what an
    older page sends instead, and they are read only when no side came. A site always has a function on (3.21)."""
    if not (funciones.merma and funciones.presentacion):
        return Decision(MERMA if funciones.merma else EMPLATADO, False, BY_FUNCTION)
    if cam.role == "return":
        return Decision(MERMA, False, BY_ROLE)
    if cam.role == "outgoing":
        return Decision(EMPLATADO, False, BY_ROLE)
    if cam.kitchen_edge is None:
        return Decision(None, False, None, refused=True)
    zone = zone_of(side, cam.kitchen_edge) if side else zone_of_old_page(record_type, dudosa)
    if zone == KITCHEN:
        return Decision(EMPLATADO, False, BY_ZONE)
    if zone == RESTAURANT:
        return Decision(MERMA, False, BY_ZONE)
    return Decision(MERMA, True, BY_NONE)
