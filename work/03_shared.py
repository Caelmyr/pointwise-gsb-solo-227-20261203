"""Test whether one fixed pair of slot parameters can explain BOTH press
groups' shared-region observations (dark+light), under either layer order.

Solo-constrained solution sets from 02_solve are recomputed here.
"""
import json
import sys

sys.path.insert(0, "/workspace/.pylibs")

BASE = "/workspace/.data/press-inputs"
card = json.load(open(BASE + "/press-card.json", encoding="utf-8"))
TOL = 2
g01 = card["合印组"][0]["观察值"]
g02 = card["合印组"][1]["观察值"]


def comp(ink, a, under):
    return tuple(round(a / 255 * ink[c] + (1 - a / 255) * under[c])
                 for c in range(3))


def fits(pred, obs):
    return all(abs(pred[c] - obs[c]) <= TOL for c in range(3))


def channel_values(a, obs_d, obs_l):
    out = []
    for v in range(256):
        pd = round(a / 255 * v)
        pl = round(a / 255 * v + (1 - a / 255) * 240)
        if abs(pd - obs_d) <= TOL and abs(pl - obs_l) <= TOL:
            out.append(v)
    return out


def slot_solutions(solo):
    res = []
    for a in range(1, 256):
        chans = [channel_values(a, solo["深"][c], solo["浅"][c])
                 for c in range(3)]
        if all(chans):
            for r in chans[0]:
                for g in chans[1]:
                    for b in chans[2]:
                        res.append(((r, g, b), a))
    return res


soloA = {"深": g02["深"]["A-only"], "浅": g02["浅"]["A-only"]}
soloB = {"深": g02["深"]["B-only"], "浅": g02["浅"]["B-only"]}
solA = slot_solutions(soloA)
solB = slot_solutions(soloB)
print("solution counts A:", len(solA), "B:", len(solB))

# shared observations: group01 dark/light and group02 dark/light
shared_obs = {
    "g01_dark": tuple(g01["深"]["shared"]),
    "g01_light": tuple(g01["浅"]["shared"]),
    "g02_dark": tuple(g02["深"]["shared"]),
    "g02_light": tuple(g02["浅"]["shared"]),
}

for order_name, bottom, top in [("A-bottom B-top", solA, solB),
                                ("B-bottom A-top", solB, solA)]:
    best = None
    hits = {"g01_dark": 0, "g01_light": 0, "g02_dark": 0, "g02_light": 0}
    both_all = []
    for (ink_b, ab) in bottom:
        under_d_b = comp(ink_b, ab, (0, 0, 0))
        under_l_b = comp(ink_b, ab, (240, 240, 240))
        for (ink_t, at) in top:
            pd = comp(ink_t, at, under_d_b)
            pl = comp(ink_t, at, under_l_b)
            ok01d = fits(pd, shared_obs["g01_dark"])
            ok01l = fits(pl, shared_obs["g01_light"])
            ok02d = fits(pd, shared_obs["g02_dark"])
            ok02l = fits(pl, shared_obs["g02_light"])
            for k, ok in [("g01_dark", ok01d), ("g01_light", ok01l),
                          ("g02_dark", ok02d), ("g02_light", ok02l)]:
                if ok:
                    hits[k] += 1
            if ok01d and ok01l and ok02d and ok02l:
                both_all.append(((ink_b, ab), (ink_t, at), pd, pl))
    print(f"\norder {order_name}: per-target hits {hits}")
    print("  solutions fitting ALL FOUR shared obs:", len(both_all))
    for s in both_all[:5]:
        print("   ", s)

# Also: for the canonical exact values, show predicted shared colors
print("\n--- canonical slot values ---")
A = ((80, 60, 40), 128)
B = ((170, 140, 70), 128)
for name, (bot, topv) in {"A-bottom B-top": (A, B),
                          "B-bottom A-top": (B, A)}.items():
    ink_b, ab = bot
    ink_t, at = topv
    pd = comp(ink_t, at, comp(ink_b, ab, (0, 0, 0)))
    pl = comp(ink_t, at, comp(ink_b, ab, (240, 240, 240)))
    print(name, "dark shared:", pd, " light shared:", pl)
print("observed g01:", shared_obs["g01_dark"], shared_obs["g01_light"])
print("observed g02:", shared_obs["g02_dark"], shared_obs["g02_light"])
