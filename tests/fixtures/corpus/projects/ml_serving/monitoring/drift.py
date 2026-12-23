"""Drift check: compare live feature distributions with the training baseline."""


def drift_score(baseline, live):
    return abs(sum(baseline) / len(baseline) - sum(live) / len(live))
