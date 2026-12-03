"""Week 10: measure how accurate the AI is on the labelled dataset (eval/dataset.csv).

  python evaluate.py                       # DEV split: use this while improving the prompt
  python evaluate.py --split test          # TEST split: run only when you have finished tuning
  python evaluate.py --tag v2              # keep results of a new prompt version separate

Why two splits? If you keep editing the prompt until the score looks good on the same emails,
you are fitting the prompt to those emails and the score is too optimistic. So we tune on the dev
split and measure ONCE on the held-back test split. The test split prints only the summary.

The run saves each result as it goes (eval/results_<tag>_<split>.csv), so if it stops (rate limit,
Ctrl+C) you can run the same command again and it continues where it stopped.
"""
import argparse
import csv
import hashlib
import os
import sys
import time

from app import evaluation as ev
from app.categories import CATEGORIES
from app.classifier import _system_prompt, classify
from app.cleaner import clean_email
from app.config import settings
from app.retry import classify_error

RESULT_FIELDS = ["id", "true", "pred", "conf", "error", "model", "prompt_sha"]


def prompt_sha():
    """A short fingerprint of the prompt + model, so results from different prompts never mix."""
    return hashlib.sha256((settings.groq_model + _system_prompt()).encode()).hexdigest()[:10]


def predict(row):
    """Ask the AI about one email. Returns (category, confidence, error_text).

    Same rules as the real pipeline: wait on a rate limit, retry temporary errors a few times,
    stop completely on a setup error (wrong key), never guess a label."""
    temporary, limited = 0, 0
    while True:
        try:
            cat, conf = classify(row["sender"], row["subject"], clean_email(row["body"], ""))
            return cat, conf, ""
        except Exception as exc:                       # noqa: BLE001 - classified below
            kind, retry_after = classify_error(exc)
            if kind == "fatal":
                raise
            if kind == "rate_limit" and limited < 8:
                limited += 1
                wait = retry_after or settings.rate_limit_pause_seconds
                print(f"   rate limit: waiting {wait:.0f} s ...")
                time.sleep(wait)
                continue
            if kind == "retry" and temporary < 2:
                temporary += 1
                time.sleep(5 * 2 ** temporary)
                continue
            return None, None, f"{type(exc).__name__}: {exc}"[:200]


def load_dataset(path, split):
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows if split == "all" else [r for r in rows if r["split"] == split]


def read_results(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def merge(dataset_rows, result_rows):
    """Join the AI's results with the correct answers into the row form app.evaluation expects."""
    by_id = {r["id"]: r for r in result_rows}
    merged = []
    for d in dataset_rows:
        r = by_id.get(d["id"])
        if r is None:
            continue
        merged.append({"id": d["id"], "split": d["split"], "difficulty": d["difficulty"],
                       "subject": d["subject"], "true": d["true_category"],
                       "pred": r["pred"] or None, "conf": float(r["conf"]) if r["conf"] else None,
                       "error": r["error"]})
    return merged


def report(rows, split, show_mistakes):
    correct, answered = ev.accuracy(rows)
    failed = len(rows) - answered
    print(f"\n=== RESULTS ({split} split, {len(rows)} emails) ===")
    print(f"Accuracy: {correct}/{answered} = {ev.percent(correct, answered):.1f}%   (guide's target: 85%)")
    if failed:
        print(f"WARNING: {failed} email(s) got no answer (errors). Run the same command again to retry them.")

    print("\nBy difficulty:")
    for name, (c, a) in ev.by_group(rows, "difficulty").items():
        print(f"  {name:6} {c}/{a} = {ev.percent(c, a):.1f}%")

    print("\nPer category (support = how many emails really belong there):")
    print(f"  {'category':14} {'support':>7} {'precision':>9} {'recall':>7} {'f1':>5}")
    for cat, m in ev.per_category(rows, list(CATEGORIES)).items():
        fmt = lambda x: "  -  " if x is None else f"{x:5.2f}"   # noqa: E731
        print(f"  {cat:14} {m['support']:7d} {fmt(m['precision']):>9} {fmt(m['recall']):>7} {fmt(m['f1']):>5}")

    print("\nMost common mistakes (true category -> what the AI said):")
    for (true, pred), n in ev.top_confusions(rows):
        print(f"  {n} x  {true} -> {pred}")

    print("\nIs the confidence trustworthy? (accuracy should rise with confidence)")
    for b in ev.confidence_bins(rows):
        if b["n"]:
            print(f"  {b['low']:.2f}-{b['high']:.2f}: {b['correct']}/{b['n']} correct = {ev.percent(b['correct'], b['n']):.0f}%")

    print("\nWhat each CONFIDENCE_THRESHOLD would do (below it -> AI/Review for a person):")
    print(f"  {'threshold':>9} {'auto-labelled':>14} {'correct':>8} {'to review':>10} {'mistakes caught':>16}")
    for t in ev.threshold_tradeoff(rows):
        print(f"  {t['threshold']:9.2f} {t['auto_labelled']:14d} {t['auto_correct']:8d} {t['sent_to_review']:10d} {t['mistakes_caught']:16d}")

    risk = ev.wrong_archive_risk(rows, settings.archive_set, settings.confidence_threshold,
                                 settings.archive_min_confidence)
    print(f"\nWrong-archive risk: {risk['would_be_archived']} of {risk['important_emails']} important "
          f"emails (Urgent/Finance/Meetings/Bills/Security) would have been archived if archiving were ON.")
    print("  (Goal: 0. The never-archive rule only protects emails the AI labels correctly.)")
    if risk["ids"]:
        print("  ids:", ", ".join(risk["ids"]))

    wrong = [r for r in rows if r["pred"] and r["pred"] != r["true"]]
    if show_mistakes and wrong:
        print(f"\nMistakes ({len(wrong)}):")
        for r in wrong:
            print(f"  {r['id']} [{r['difficulty']}] {r['subject'][:48]:48} true={r['true']}  AI={r['pred']} ({r['conf']})")
    elif wrong:
        print(f"\n{len(wrong)} mistakes. Details hidden on purpose: the test split must not guide prompt edits.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset", default=os.path.join("eval", "dataset.csv"))
    p.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    p.add_argument("--tag", default="baseline", help="name for this prompt version (default: baseline)")
    p.add_argument("--limit", type=int, default=None, help="only the first N emails (for a quick trial)")
    args = p.parse_args(argv)

    data = load_dataset(args.dataset, args.split)
    if args.limit:
        data = data[:args.limit]
    out_path = os.path.join(os.path.dirname(args.dataset), f"results_{args.tag}_{args.split}.csv")
    sha = prompt_sha()
    done = read_results(out_path)
    if done and any(r["prompt_sha"] != sha for r in done):
        print(f"{out_path} was made with a different prompt or model. Use a new --tag for this version.")
        return 2
    finished = {r["id"] for r in done if not r["error"]}
    if finished:
        print(f"Continuing: {len(finished)} emails already done.")
    done = [r for r in done if r["id"] in finished]          # failed ones are retried

    todo = [d for d in data if d["id"] not in finished]
    print(f"Model: {settings.groq_model} | prompt {sha} | {len(todo)} emails to classify "
          f"(about {len(todo) * (settings.llm_delay_seconds + 1.5) / 60:.1f} min)")
    # Rewrite the file from what is already finished, then append each new result as it arrives.
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=RESULT_FIELDS)
        w.writeheader()
        w.writerows(done)
        f.flush()
        for i, d in enumerate(todo, 1):
            try:
                cat, conf, err = predict(d)
            except Exception as exc:                  # noqa: BLE001 - setup error: stop clearly
                print(f"\nSTOPPED: {type(exc).__name__}: {exc}\nFix the cause (check GROQ_API_KEY / GROQ_MODEL in .env) "
                      "and run the same command again; finished emails are kept.")
                return 1
            row = {"id": d["id"], "true": d["true_category"], "pred": cat or "", "conf": "" if conf is None else conf,
                   "error": err, "model": settings.groq_model, "prompt_sha": sha}
            w.writerow(row)
            f.flush()
            done.append(row)
            if args.split == "dev":
                mark = "ERROR" if err else ("ok " if cat == d["true_category"] else "MISS")
                print(f"[{i}/{len(todo)}] {mark} {d['id']} {d['subject'][:40]:40} -> {cat} ({conf})")
            else:   # test/all: show progress only, so the held-back emails cannot guide prompt edits
                print(f"[{i}/{len(todo)}] {d['id']}" + (f"  ERROR: {err}" if err else ""))
            time.sleep(settings.llm_delay_seconds)

    report(merge(data, read_results(out_path)), args.split, show_mistakes=args.split != "test")
    print(f"\nSaved: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
