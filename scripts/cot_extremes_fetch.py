"""usage: python -I scripts/cot_extremes_fetch.py OUT_DIR  (Yahoo daily 2006→, research only)"""
import json, sys, time, urllib.request, os
T = {"EUR": "EURUSD=X", "GBP": "GBPUSD=X", "AUD": "AUDUSD=X", "NZD": "NZDUSD=X", "JPY": "JPY=X",
     "CHF": "CHF=X", "CAD": "CAD=X", "XAU": "GC=F", "XAG": "SI=F", "CL": "CL=F"}
out = sys.argv[1]
for m, t in T.items():
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1=1136073600&period2=1796083200&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=30))["chart"]["result"][0]
        q = d["indicators"]["quote"][0]
        rows = [(ts, o, h, l, c) for ts, o, h, l, c in zip(d["timestamp"], q["open"], q["high"], q["low"], q["close"]) if c]
        json.dump(rows, open(os.path.join(out, m + ".json"), "w"))
        print(m, len(rows), time.strftime("%Y-%m-%d", time.gmtime(rows[0][0])), time.strftime("%Y-%m-%d", time.gmtime(rows[-1][0])))
    except Exception as e:
        print(m, "ERR", e)
    time.sleep(1)
