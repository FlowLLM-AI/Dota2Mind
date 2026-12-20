"""Offline comparison frozen before minute 25 of the independent-clock game."""

# This threshold only denotes proximity. It does not assert enemy spell readiness.
START = 25 * 60
NEAR = 625.0


def review(rows, confusion):
    rows = [r for r in rows if r["time"] >= START]

    def score(prediction):
        return confusion([(prediction(r), r["damage"] > 0) for r in rows])

    current = score(lambda r: r["focus"] > 0)
    candidate = score(lambda r: r["exposed"] > 0 or r["distance"] <= NEAR)
    # Same cost for an unnecessary alarm and a missed incoming hit.
    return dict(
        start_seconds=START,
        near=NEAR,
        current=current,
        candidate=candidate,
        gained_hits=candidate["tp"] - current["tp"],
        extra_false_alerts=candidate["fp"] - current["fp"],
        fewer_errors=current["fn"] + current["fp"] - candidate["fn"] - candidate["fp"],
    )
