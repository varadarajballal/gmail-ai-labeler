"""Week 10: measuring how accurate the AI is.

Every function takes a list of "rows". A row is a dict with at least:
    true  - the correct category (written by a human)
    pred  - the category the AI chose, or None if the AI call failed
    conf  - the AI's confidence (0..1) or None
(and optionally id, difficulty, split, subject)
"""
from collections import Counter

from .actions import NEVER_ARCHIVE


def accuracy(rows):
    """Return (correct, answered). Rows where the AI call failed are not counted as answered."""
    answered = [r for r in rows if r.get("pred")]
    correct = sum(1 for r in answered if r["pred"] == r["true"])
    return correct, len(answered)


def percent(correct, total):
    return 0.0 if total == 0 else 100.0 * correct / total


def per_category(rows, categories):
    """Precision, recall and F1 for each category.

    precision = of the emails the AI put in this category, how many really belong there
    recall    = of the emails that really belong here, how many the AI found
    f1        = one number combining the two (their harmonic mean)
    """
    answered = [r for r in rows if r.get("pred")]
    out = {}
    for cat in categories:
        tp = sum(1 for r in answered if r["pred"] == cat and r["true"] == cat)
        fp = sum(1 for r in answered if r["pred"] == cat and r["true"] != cat)
        fn = sum(1 for r in answered if r["pred"] != cat and r["true"] == cat)
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1 = (2 * precision * recall / (precision + recall)
              if precision is not None and recall is not None and precision + recall else
              (0.0 if (precision is not None and recall is not None) else None))
        out[cat] = {"support": tp + fn, "precision": precision, "recall": recall, "f1": f1}
    return out


def top_confusions(rows, n=8):
    """The most common mistakes as ((true, predicted), count)."""
    errors = Counter((r["true"], r["pred"]) for r in rows if r.get("pred") and r["pred"] != r["true"])
    return errors.most_common(n)


def by_group(rows, key):
    """Accuracy per value of a row field, e.g. key="difficulty" -> {"easy": (correct, answered), ...}."""
    groups = {}
    for value in sorted({r[key] for r in rows if key in r}):
        groups[value] = accuracy([r for r in rows if r.get(key) == value])
    return groups


def confidence_bins(rows, edges=(0.0, 0.8, 0.9, 0.95, 1.01)):
    """Accuracy for each confidence range. If the AI's confidence is trustworthy, accuracy should
    rise from the first range to the last."""
    result = []
    answered = [r for r in rows if r.get("pred") and r.get("conf") is not None]
    for lo, hi in zip(edges, edges[1:]):
        inside = [r for r in answered if lo <= r["conf"] < hi]
        correct, total = accuracy(inside)
        result.append({"low": lo, "high": min(hi, 1.0), "n": total, "correct": correct})
    return result


def threshold_tradeoff(rows, thresholds=(0.5, 0.7, 0.8, 0.9, 0.95)):
    """What would each CONFIDENCE_THRESHOLD do? Emails below it go to AI/Review (a person checks
    them); the rest are labelled automatically. Shows how many are auto-labelled and how accurate
    those are, versus how many mistakes get caught by review."""
    answered = [r for r in rows if r.get("pred") and r.get("conf") is not None]
    out = []
    for t in thresholds:
        auto = [r for r in answered if r["conf"] >= t]
        correct, total = accuracy(auto)
        wrong_total = sum(1 for r in answered if r["pred"] != r["true"])
        out.append({"threshold": t, "auto_labelled": total, "auto_correct": correct,
                    "sent_to_review": len(answered) - total,
                    "mistakes_caught": wrong_total - (total - correct)})
    return out


def wrong_archive_risk(rows, archive_categories, threshold, archive_min_confidence):
    """How many IMPORTANT emails would be archived if archiving were switched on?

    The never-archive rule looks at the category the AI CHOSE. So if the AI wrongly calls an
    important email (e.g. a real Urgent one) "Promotions" with high confidence, the rule does not
    protect it. This counts exactly those cases. The goal is zero.
    """
    needed = max(threshold, archive_min_confidence)
    important = [r for r in rows if r["true"] in NEVER_ARCHIVE]
    at_risk = [r for r in important
               if r.get("pred") in archive_categories and r["pred"] not in NEVER_ARCHIVE
               and r.get("conf") is not None and r["conf"] >= needed]
    return {"important_emails": len(important), "would_be_archived": len(at_risk),
            "ids": [r.get("id") for r in at_risk]}
