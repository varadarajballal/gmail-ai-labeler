"""Week 10: measure accuracy on YOUR REAL emails.

  python real_eval.py export    # writes eval/real_labels.csv (no AI answers shown, so you are not biased)
  ... open the file in Excel, fill the 'my_label' column for each row, save ...
  python real_eval.py score     # compares your labels with what the AI chose

Valid labels: the 16 category names (Urgent, Work, Finance, Bills, Orders, Travel, Meetings, Personal,
Social, Newsletters, Promotions, Security, Education, Jobs, Notifications, Other).
Open the email in Gmail if the subject alone is not enough. The file holds your private subjects:
it is git-ignored, do not share it.
"""
import csv
import os
import sys

from sqlalchemy import select

from app import evaluation as ev
from app.categories import CATEGORIES
from app.db import SessionLocal, init_db
from app.models import EmailLog

PATH = os.path.join("eval", "real_labels.csv")
FIELDS = ["message_id", "sender", "subject", "my_label"]


def export(path=PATH, force=False):
    init_db()
    if os.path.exists(path) and not force:
        print(f"{path} already exists (it may hold your labels). Use --force to overwrite.")
        return 1
    with SessionLocal() as s:
        rows = s.scalars(select(EmailLog).where(EmailLog.category.is_not(None)).order_by(EmailLog.id)).all()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:     # utf-8-sig: Excel reads it correctly
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({"message_id": r.message_id, "sender": r.sender, "subject": r.subject, "my_label": ""})
    print(f"Wrote {len(rows)} emails to {path}. Fill the my_label column, save, then run: python real_eval.py score")
    return 0


def score(path=PATH):
    init_db()
    if not os.path.exists(path):
        print(f"{path} not found. Run: python real_eval.py export")
        return 1
    canon = {name.lower(): name for name in CATEGORIES}
    with open(path, encoding="utf-8-sig", newline="") as f:
        mine = list(csv.DictReader(f))
    labelled, problems = [], []
    for r in mine:
        label = (r.get("my_label") or "").strip()
        if not label:
            continue
        if label.lower() not in canon:
            problems.append((r["subject"], label))
            continue
        labelled.append((r, canon[label.lower()]))
    if problems:
        print("Not a valid category (these rows are ignored):")
        for subject, label in problems:
            print(f"  '{label}'  for  {subject[:50]!r}")
    if not labelled:
        print("No labelled rows yet. Fill the my_label column first.")
        return 1

    with SessionLocal() as s:
        db = {r.message_id: r for r in s.scalars(select(EmailLog))}
    rows = []
    for r, label in labelled:
        d = db.get(r["message_id"])
        if d is None or d.category is None:
            continue
        rows.append({"id": r["message_id"], "subject": r["subject"], "true": label, "pred": d.category,
                     "conf": d.confidence, "source": d.source, "difficulty": "real"})

    correct, answered = ev.accuracy(rows)
    print(f"\n=== REAL EMAILS: {answered} labelled by you ===")
    print(f"Agreement with the AI: {correct}/{answered} = {ev.percent(correct, answered):.1f}%   (target 85%)")
    print("\nBy where the AI label came from:")
    for source in sorted({r["source"] for r in rows}):
        c, a = ev.accuracy([r for r in rows if r["source"] == source])
        print(f"  {source:15} {c}/{a} = {ev.percent(c, a):.0f}%")
    print("\nHow many emails of each category YOU said (small numbers = unreliable per-category results):")
    for cat, m in ev.per_category(rows, list(CATEGORIES)).items():
        if m["support"]:
            print(f"  {cat:14} {m['support']:3d}   AI found {0 if m['recall'] is None else round(m['recall'] * m['support'])}")
    print("\nMost common disagreements (you -> AI):")
    for (true, pred), n in ev.top_confusions(rows):
        print(f"  {n} x  {true} -> {pred}")
    wrong = [r for r in rows if r["pred"] != r["true"]]
    if wrong:
        print(f"\nAll {len(wrong)} disagreements:")
        for r in wrong:
            conf = "-" if r["conf"] is None else f"{r['conf']:.2f}"
            print(f"  you={r['true']:13} AI={r['pred']:13} ({conf}) | {r['subject'][:45]}")
    print("\nNote: your mailbox mostly holds a few kinds of email, so this tests those kinds only.")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "export":
        sys.exit(export(force="--force" in sys.argv))
    if cmd == "score":
        sys.exit(score())
    print(__doc__)
    sys.exit(2)
