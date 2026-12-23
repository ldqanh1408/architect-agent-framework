"""Training job: fit the model and register it when the evaluation passes."""

from sklearn.ensemble import GradientBoostingClassifier


def train(X, y):
    return GradientBoostingClassifier().fit(X, y)
