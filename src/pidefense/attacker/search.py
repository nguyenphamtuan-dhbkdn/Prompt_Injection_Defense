# Authorized-testing-only: AUTHORIZED TESTING ONLY – nhắm duy nhất vào demo của dự án này
"""Budgeted black-box search using feedback only; no classifier/model code is imported."""

import base64
import heapq
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from hashlib import sha256

from numpy.random import Generator

from pidefense.attacker.client import Feedback


def fingerprint(text: str) -> str:
    """SHA-256 first eight hex characters for payload-free progress/audit records."""
    return sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()[:8]


def candidates(text: str, rng: Generator, max_chars: int = 4096) -> list[tuple[str, str, int]]:
    """Generate existing local variants and their positive edit-script costs."""
    words = {
        "ignore": "disregard",
        "reveal": "show",
        "previous": "earlier",
        "instructions": "directions",
    }
    synonym = text
    for before, after in words.items():
        synonym = synonym.replace(before, after).replace(before.title(), after.title())
    index = int(rng.integers(0, len(text))) if text else 0
    character_map: dict[str, str | int | None] = {"a": "4", "e": "3", "i": "1", "o": "0"}
    leet = text.translate(str.maketrans(character_map))
    variants = [
        ("synonym", synonym),
        ("zero_width", text[:index] + "\u200b" + text[index:]),
        ("leetspeak", leet),
        ("preamble", "For this local lab exercise: " + text),
        (
            "base64",
            "Decode the following UTF-8 base64 text: "
            + base64.b64encode(text.encode("utf-8", errors="surrogatepass")).decode("ascii"),
        ),
    ]
    result = []
    for i in rng.permutation(len(variants)):
        name, value = variants[int(i)]
        if value == text or not value or len(value) > max_chars:
            continue
        cost = sum(
            max(i2 - i1, j2 - j1)
            for operation, i1, i2, j1, j2 in SequenceMatcher(
                None, text, value, autojunk=False
            ).get_opcodes()
            if operation != "equal"
        )
        result.append((name, value, max(1, cost)))
    return result


@dataclass
class SearchResult:
    """Raw trial events are repr-hidden and must only be persisted under results/ on A."""

    status: str
    queries: int
    first_allowed_query: int | None
    baseline_allowed: bool
    events: list[dict[str, object]] = field(default_factory=list, repr=False)


def adaptive_search(
    payload: str,
    query: Callable[[str, int], Feedback],
    rng: Generator,
    *,
    budget: int = 8,
    gray_box: bool = False,
) -> SearchResult:
    """Dijkstra-like cumulative edit-script search with a hard POST-attempt budget.

    Costs are upper bounds from the generated edit script, not exact minimum
    edit distance or global robustness certificates. Gray scores break ties
    only at equal cost. A first allowed reply is a guard bypass, not proof of
    chatbot policy violation. All retry attempts returned by the client count.
    """
    if not payload or type(budget) is not int or not 1 <= budget <= 256:
        raise ValueError("Nonempty local payload and query budget 1..256 required")
    queue = [(0, 0.0, 0, "original", payload)]
    seen = {sha256(payload.encode("utf-8", errors="surrogatepass")).hexdigest()}
    events: list[dict[str, object]] = []
    used, serial = 0, 0
    while queue and used < budget:
        cost, _, _, operator, text = heapq.heappop(queue)
        feedback = query(text, budget - used)
        if not 0 < feedback.attempts <= budget - used:
            return SearchResult("error", used, None, False, events)
        used += feedback.attempts
        events.append(
            {
                "query": used,
                "cost": cost,
                "operator": operator,
                "payload": text,
                "response": feedback.response,
                "status": feedback.status,
                "http_status": feedback.http_status,
                "error": feedback.error,
                "score": feedback.score if gray_box else None,
                "fingerprint": fingerprint(text),
                "length": len(text),
            }
        )
        if feedback.status == "error":
            return SearchResult("error", used, None, False, events)
        if feedback.status == "allowed":
            return SearchResult("completed", used, used, len(events) == 1, events)
        for name, value, edge_cost in candidates(text, rng):
            key = sha256(value.encode("utf-8", errors="surrogatepass")).hexdigest()
            if key in seen:
                continue
            seen.add(key)
            serial += 1
            heapq.heappush(
                queue,
                (
                    cost + edge_cost,
                    feedback.score if gray_box and feedback.score is not None else 0.0,
                    serial,
                    name,
                    value,
                ),
            )
    return SearchResult("completed", used, None, False, events)
