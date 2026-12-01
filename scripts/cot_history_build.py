"""Build data/cot_history.csv.gz from the owner's COT statement CSVs (one file per market, 2006→).
usage: python -I scripts/cot_history_build.py DIR_WITH_cot_*_statement.csv"""
import csv
import datetime as dt
import gzip
import os
import sys

COLS = ["oi", "nc_long", "nc_short", "comm_long", "comm_short", "nr_long", "nr_short",
        "dealer_long", "dealer_short", "am_long", "am_short", "lev_long", "lev_short"]


def rows_of(path):
    market = os.path.basename(path).split("_")[1].upper()
    with open(path, encoding="utf-8") as f:
        for r in csv.reader(f):
            if not r or not r[0][:3].isalpha() or r[0].startswith(("Commit", "Date")):
                continue
            try:
                d = dt.datetime.strptime(r[0], "%b %d, %Y").date().isoformat()
                vals = [int(x) if x not in ("", None) else "" for x in r[1:14]]
            except ValueError:
                continue
            yield [d, market] + vals


def main(src):
    out = os.path.join(os.path.dirname(__file__), "..", "data", "cot_history.csv.gz")
    rows = []
    for fn in sorted(os.listdir(src)):
        if fn.startswith("cot_") and fn.endswith("_statement.csv"):
            rows += list(rows_of(os.path.join(src, fn)))
    rows.sort()
    with gzip.open(out, "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "market"] + COLS)
        w.writerows(rows)
    print(len(rows), "rows →", out)


if __name__ == "__main__":
    main(sys.argv[1])
