import csv
import time

from app.classifier import ClassificationError, classify
from app.cleaner import clean_email
from app.gmail_client import get_message, get_service, list_message_ids

LIMIT = 20


def main():
    service = get_service()
    ids = list_message_ids(service, max_results=LIMIT)
    rows = []
    for i, mid in enumerate(ids, 1):
        m = get_message(service, mid)
        body = clean_email(m["plain"], m["html"])
        try:
            category, conf = classify(m["from"], m["subject"], body)
            status = "ok"
        except ClassificationError as e:
            category, conf, status = "", "", f"failed: {e}"
        except Exception as e:  # network, rate limit (429), etc.
            category, conf, status = "", "", f"error: {type(e).__name__}"
        print(f"{i:2}. [{category or '-':13}] {conf!s:5} | {m['subject'][:55]}")
        rows.append([mid, m["from"], m["subject"], category, conf, status, ""])
        time.sleep(2.5)

    with open("week2_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "from", "subject", "category", "confidence", "status", "my_label"])
        w.writerows(rows)
    ok = sum(1 for r in rows if r[5] == "ok")
    print(f"\nClassified {ok}/{len(rows)} emails. Saved to week2_results.csv")


if __name__ == "__main__":
    main()
