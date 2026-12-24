"""Quanto fidarsi di una query: gli indizi diventano una probabilità che sia giusta."""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

NEVER = -1.0  # confidenza quando nessun tentativo funziona: sotto qualunque soglia
N_THRESHOLDS = 40


@dataclass(frozen=True)
class Confidence:
    """Regressione logistica su indizi standardizzati: pochi numeri, leggibili uno per uno."""

    names: tuple[str, ...]
    mean: np.ndarray
    scale: np.ndarray
    weights: np.ndarray
    bias: float

    def __call__(self, signals: dict[str, float] | None) -> float:
        if signals is None:
            return NEVER
        return float(1 / (1 + np.exp(-(self.contributions(signals).sum() + self.bias))))

    def contributions(self, signals: dict[str, float]) -> np.ndarray:
        """Di quanto ogni indizio sposta il giudizio, rispetto a una query media."""
        values = np.array([signals[name] for name in self.names])
        return (values - self.mean) / self.scale * self.weights

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps(
                {
                    "names": self.names,
                    "mean": self.mean.tolist(),
                    "scale": self.scale.tolist(),
                    "weights": self.weights.tolist(),
                    "bias": self.bias,
                },
                indent=1,
            )
            + "\n",
            "utf-8",
            newline="\n",
        )

    @classmethod
    def load(cls, path: Path) -> "Confidence":
        saved = json.loads(path.read_text("utf-8"))
        arrays = {key: np.array(saved[key]) for key in ("mean", "scale", "weights")}
        return cls(tuple(saved["names"]), bias=saved["bias"], **arrays)


def fit(
    signals: list[dict[str, float]],
    right: np.ndarray,
    databases: list[str],
    names: tuple[str, ...] | None = None,
) -> Confidence:
    """Ogni database pesa uguale, come nelle garanzie."""
    names = names or tuple(sorted(signals[0]))
    values = np.array([[row[name] for name in names] for row in signals])
    mean, scale = values.mean(axis=0), values.std(axis=0)
    scale = np.where(scale > 0, scale, 1.0)
    _, codes, sizes = np.unique(databases, return_inverse=True, return_counts=True)
    model = LogisticRegression(alpha=10.0, max_iter=2000)
    model.fit((values - mean) / scale, right, sample_weight=1 / sizes[codes] * sizes.mean())
    return Confidence(names, mean, scale, model.coef_[0], float(model.intercept_[0]))


def out_of_fold(signals, right, databases, names=None, folds: int = 10) -> np.ndarray:
    """La confidenza che ogni domanda avrebbe avuto senza il suo database nella stima."""
    result = np.zeros(len(signals))
    for train, test in GroupKFold(folds).split(signals, groups=databases):
        model = fit([signals[i] for i in train], right[train], [databases[i] for i in train], names)
        result[test] = [model(signals[i]) for i in test]
    return result


def threshold_grid(confidence: np.ndarray) -> np.ndarray:
    """Le soglie che si potranno scegliere: quantili della confidenza sui dati di stima."""
    return np.unique(np.quantile(confidence, np.linspace(0, 0.975, N_THRESHOLDS)))
