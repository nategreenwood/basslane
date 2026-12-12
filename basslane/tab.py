"""Choose a string and fret for every note, keeping the fretting hand's movement small."""
from __future__ import annotations

STANDARD_4 = {"name": "Standard", "names": ["E", "A", "D", "G"], "midi": [28, 33, 38, 43]}
DROP_D_4 = {"name": "Drop D", "names": ["D", "A", "D", "G"], "midi": [26, 33, 38, 43]}
MAX_FRET = 20


def choose_tuning(notes: list[dict]) -> dict:
    """Drop D when a real share of the line sits below low E (D1/D#1); otherwise standard."""
    if not notes:
        return STANDARD_4
    low = sum(1 for n in notes if n["midi"] in (26, 27))
    return DROP_D_4 if low >= max(4, 0.02 * len(notes)) else STANDARD_4


def _unary(fret: int) -> float:
    # favour the low positions a learner can reach; open strings slightly preferred
    cost = 0.04 * fret
    if fret > 12:
        cost += 0.25 * (fret - 12)
    if fret == 0:
        cost -= 0.05
    return cost


def _transition(a: tuple[int, int], b: tuple[int, int], gap: float) -> float:
    (s1, f1), (s2, f2) = a, b
    if f1 == 0 and f2 == 0:
        move = 0.0
    elif f1 == 0 or f2 == 0:
        move = 0.3  # an open string frees the hand; small flat cost
    else:
        d = abs(f2 - f1)
        move = 0.15 * d + 0.8 * max(0, d - 3)  # a 4-fret span is free-ish; shifts cost more
    move /= 1.0 + 2.0 * max(0.0, gap - 0.15)  # long rests leave time to shift position
    return move + 0.15 * abs(s2 - s1)


def assign_tab(notes: list[dict], tuning: dict = STANDARD_4, max_fret: int = MAX_FRET) -> list[dict]:
    """Adds `string` (0 = lowest) and `fret` to each note, in place. Out-of-range notes are moved by
    octaves into range and flagged `octaveShifted`."""
    opens = tuning["midi"]
    lo, hi = opens[0], opens[-1] + max_fret
    cands: list[list[tuple[int, int]]] = []
    for n in notes:
        p = n["midi"]
        while p < lo:
            p += 12
        while p > hi:
            p -= 12
        if p != n["midi"]:
            n["octaveShifted"] = True
            n["midi"] = p
        cands.append([(s, p - o) for s, o in enumerate(opens) if 0 <= p - o <= max_fret])

    if not notes:
        return notes

    # Viterbi over (string, fret) choices
    costs = [_unary(f) for _, f in cands[0]]
    back: list[list[int]] = [[-1] * len(cands[0])]
    for i in range(1, len(notes)):
        gap = notes[i]["t"] - (notes[i - 1]["t"] + notes[i - 1]["d"])
        new_costs, ptrs = [], []
        for c in cands[i]:
            best_j, best = 0, float("inf")
            for j, pc in enumerate(cands[i - 1]):
                v = costs[j] + _transition(pc, c, gap)
                if v < best:
                    best_j, best = j, v
            new_costs.append(best + _unary(c[1]))
            ptrs.append(best_j)
        costs, back = new_costs, back + [ptrs]

    k = min(range(len(costs)), key=costs.__getitem__)
    for i in range(len(notes) - 1, -1, -1):
        s, f = cands[i][k]
        notes[i]["string"], notes[i]["fret"] = s, f
        k = back[i][k]
    return notes
