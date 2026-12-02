"""Solve ink slot parameters (RGB ink code + alpha) from solo observations.

Rules (press-card):
  out = (a/255)*ink + (1-a/255)*under, per channel, integer codes.
  Tolerance: |observed - predicted| <= 2 per channel.
  Dark paper = (0,0,0), light paper = (240,240,240).
"""
import json
import sys

sys.path.insert(0, "/workspace/.pylibs")

BASE = "/workspace/.data/press-inputs"
card = json.load(open(BASE + "/press-card.json", encoding="utf-8"))
TOL = 2
DARK = tuple(card["原纸底"]["深"])
LIGHT = tuple(card["原纸底"]["浅"])

g01 = card["合印组"][0]["观察值"]
g02 = card["合印组"][1]["观察值"]


def comp(ink, a, under):
    return tuple(round(a / 255 * ink[c] + (1 - a / 255) * under[c])
                 for c in range(3))


def fits(pred, obs):
    return all(abs(pred[c] - obs[c]) <= TOL for c in range(3))


def channel_values(a, obs_d, obs_l):
    """All ink channel values fitting both papers for a given alpha."""
    out = []
    for v in range(256):
        pd = round(a / 255 * v)
        pl = round(a / 255 * v + (1 - a / 255) * 240)
        if abs(pd - obs_d) <= TOL and abs(pl - obs_l) <= TOL:
            out.append(v)
    return out


def solve_slot(solo_dark_obs, solo_light_obs):
    per_alpha = []
    for a in range(1, 256):
        chans = [channel_values(a, solo_dark_obs[c], solo_light_obs[c])
                 for c in range(3)]
        if all(chans):
            per_alpha.append((a, chans))
    return per_alpha


for slot, key in [("A", "A-only"), ("B", "B-only")]:
    per_alpha = solve_slot(tuple(g02["深"][key]), tuple(g02["浅"][key]))
    total = 1
    print(f"slot {slot}: feasible alphas = {[a for a,_ in per_alpha]}")
    for a, chans in per_alpha:
        n = 1
        for ch in chans:
            n *= len(ch)
        total += n
        print(f"  alpha={a}: counts={[len(c) for c in chans]} "
              f"ranges={[(c[0], c[-1]) for c in chans]}")
    # canonical exact solution
    for a in (128, 127):
        chans = [channel_values(a, g02['深'][key][c], g02['浅'][key][c])
                 for c in range(3)]
        print(f"  alpha={a} channel sets: {chans}")
