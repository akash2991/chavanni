"""Pair two lists of payments without ever guessing.

Two items are paired only when each is the other's single best candidate. Items that no rule can
tell apart, such as two equal payments on one day, are paired only when both sides have as many of
them: then every way of pairing gives the same figures. Whatever stays tied is left for a person.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Sequence
from itertools import combinations

Rank = tuple[int, ...]
# Beyond this many payments in one sum, an exact total is more likely to be chance.
MAX_PARTS = 6
_MAX_CANDIDATES = 14


def pair_best[L, R](
    left: Sequence[L],
    right: Sequence[R],
    rank: Callable[[L, R], Rank | None],
    *,
    twin_left: Callable[[L], Hashable],
    twin_right: Callable[[R], Hashable],
    near: Callable[[L], Iterable[int]] | None = None,
) -> list[tuple[list[int], list[int]]]:
    """Groups of (left, right) indexes that belong together. `rank` is None when a pair can't."""
    lefts: dict[Hashable, list[int]] = defaultdict(list)
    rights: dict[Hashable, list[int]] = defaultdict(list)
    for i, item in enumerate(left):
        lefts[twin_left(item)].append(i)
    group_of: dict[int, Hashable] = {}
    for j, item in enumerate(right):
        key = twin_right(item)
        rights[key].append(j)
        group_of[j] = key
    edges_left: dict[Hashable, dict[Hashable, Rank]] = {}
    edges_right: dict[Hashable, dict[Hashable, Rank]] = defaultdict(dict)
    for key, members in lefts.items():
        item = left[members[0]]
        found: dict[Hashable, Rank] = {}
        for j in near(item) if near else range(len(right)):
            other = group_of[j]
            if other not in found and (score := rank(item, right[j])) is not None:
                found[other] = score
                edges_right[other][key] = score
        edges_left[key] = found

    paired: list[tuple[list[int], list[int]]] = []
    changed = True
    while changed:
        changed = False
        for key in list(edges_left):
            best = _single_best(edges_left[key])
            if best is None or _single_best(edges_right[best]) != key:
                continue
            if len(lefts[key]) != len(rights[best]):
                continue
            paired.append((lefts[key], rights[best]))
            for other in edges_left.pop(key):
                edges_right[other].pop(key, None)
            for other in edges_right.pop(best):
                edges_left[other].pop(best, None)
            changed = True
    return paired


def _single_best(edges: dict[Hashable, Rank]) -> Hashable | None:
    if not edges:
        return None
    low = min(edges.values())
    best = [k for k, v in edges.items() if v == low]
    return best[0] if len(best) == 1 else None


def exact_parts[T](
    items: Sequence[T], fits: Callable[[Sequence[T]], bool], twin: Callable[[T], Hashable]
) -> list[T] | None:
    """The one set of two or more items that `fits`; None when there is none, or a choice of sets."""
    if len(items) < 2:
        return None
    # All of them, when nothing tells them apart, is no choice: a UPI limit splits one payment in many.
    if len({twin(item) for item in items}) == 1 and fits(items):
        return list(items)
    if len(items) > _MAX_CANDIDATES:
        return None
    totals: dict[Hashable, int] = defaultdict(int)
    for item in items:
        totals[twin(item)] += 1
    found: dict[frozenset[tuple[Hashable, int]], list[T]] = {}
    for size in range(2, min(MAX_PARTS, len(items)) + 1):
        for chosen in combinations(items, size):
            if not fits(chosen):
                continue
            counts: dict[Hashable, int] = defaultdict(int)
            for item in chosen:
                counts[twin(item)] += 1
            found[frozenset(counts.items())] = list(chosen)
            if len(found) > 1:
                return None
    if not found:
        return None
    (counts_used, parts), = found.items()
    # Taking some of a set of twins would be picking between equals.
    return parts if all(totals[k] == n for k, n in counts_used) else None
