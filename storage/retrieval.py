"""Select evidence by relevance rather than a fixed result count."""

import numpy as np


def relevant_indices(scores, eligible=None, include_all=False):
    indices = np.asarray(eligible if eligible is not None else range(len(scores)), dtype=int)
    if not len(indices):
        return indices
    ranked = indices[np.argsort(-scores[indices], kind="stable")]
    if include_all:
        return ranked
    best = float(scores[ranked[0]])
    # Reject weak matches and retain the high-relevance band for this query.
    threshold = max(0.25, best - 0.15, best * 0.65)
    return ranked[scores[ranked] >= threshold]
