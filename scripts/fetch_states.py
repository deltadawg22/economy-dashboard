"""Build data/state_data.json: an economic snapshot for each U.S. state + DC from FRED.

Run: python3 scripts/fetch_states.py [output_path]
Series per state (XX = postal code):
  XXUR      unemployment rate, monthly, SA (BLS LAUS)
  XXNA      total nonfarm jobs, thousands, monthly, SA (BLS CES) -> year-over-year % change
  XXICLAIMS initial jobless claims, weekly, NSA (DOL) -> latest week vs same week a year ago
  XXSTHPI   FHFA all-transactions house price index, quarterly -> year-over-year % change
  XXBPPRIV  new private housing units authorized (building permits), monthly, NSA (Census)
            -> last 12 months total vs the 12 months before
"""
import csv, io, json, sys, time, urllib.request, datetime as dt

STATES = {"AL":"Alabama","AK":"Alaska","AZ":"Arizona","AR":"Arkansas","CA":"California","CO":"Colorado","CT":"Connecticut","DE":"Delaware","DC":"District of Columbia","FL":"Florida","GA":"Georgia","HI":"Hawaii","ID":"Idaho","IL":"Illinois","IN":"Indiana","IA":"Iowa","KS":"Kansas","KY":"Kentucky","LA":"Louisiana","ME":"Maine","MD":"Maryland","MA":"Massachusetts","MI":"Michigan","MN":"Minnesota","MS":"Mississippi","MO":"Missouri","MT":"Montana","NE":"Nebraska","NV":"Nevada","NH":"New Hampshire","NJ":"New Jersey","NM":"New Mexico","NY":"New York","NC":"North Carolina","ND":"North Dakota","OH":"Ohio","OK":"Oklahoma","OR":"Oregon","PA":"Pennsylvania","RI":"Rhode Island","SC":"South Carolina","SD":"South Dakota","TN":"Tennessee","TX":"Texas","UT":"Utah","VT":"Vermont","VA":"Virginia","WA":"Washington","WV":"West Virginia","WI":"Wisconsin","WY":"Wyoming"}
FIPS = {"AL":"01","AK":"02","AZ":"04","AR":"05","CA":"06","CO":"08","CT":"09","DE":"10","DC":"11","FL":"12","GA":"13","HI":"15","ID":"16","IL":"17","IN":"18","IA":"19","KS":"20","KY":"21","LA":"22","ME":"23","MD":"24","MA":"25","MI":"26","MN":"27","MS":"28","MO":"29","MT":"30","NE":"31","NV":"32","NH":"33","NJ":"34","NM":"35","NY":"36","NC":"37","ND":"38","OH":"39","OK":"40","OR":"41","PA":"42","RI":"44","SC":"45","SD":"46","TN":"47","TX":"48","UT":"49","VT":"50","VA":"51","WA":"53","WV":"54","WI":"55","WY":"56"}

_CACHE = {}  # (sid, start) -> points, filled in parallel by prefetch()

def prefetch(sids, start, workers=12):
    """Download many series at once: FRED can take several seconds per request,
    so fetching ~260 series one after another can take over half an hour."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(workers) as ex:
        for sid, pts in zip(sids, ex.map(lambda s: _download(s, start), sids)):
            _CACHE[(sid, start)] = pts

def series(sid, start):
    if (sid, start) in _CACHE: return _CACHE[(sid, start)]
    return _download(sid, start)

def _download(sid, start):
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                rows = list(csv.reader(io.StringIO(r.read().decode())))
            out = []
            for d, v in rows[1:]:
                if v not in ("", "."):
                    out.append((d, float(v)))
            return out
        except Exception:
            time.sleep(2 + attempt * 3)
    return []

def mon(d):  # '2026-10-01' -> 'Oct 2026'
    return dt.date.fromisoformat(d).strftime("%b %Y")

def qtr(d):
    x = dt.date.fromisoformat(d); return f"Q{(x.month - 1)//3 + 1} {x.year}"

def prior_month(pts):
    """(value, 'Mon YYYY') for the same month a year before the latest point.
    If that month is missing (e.g. Oct 2025, not collected during the government shutdown),
    use the nearest month before it, then after it, and say which month was used."""
    d = dt.date.fromisoformat(pts[-1][0]); base = d.replace(year=d.year - 1)
    have = dict(pts)
    for off in (0, -1, 1):
        m = base.month + off; y = base.year + (m - 1) // 12; m = (m - 1) % 12 + 1
        k = dt.date(y, m, 1).isoformat()
        if k in have: return have[k], mon(k)
    return None, None

def yoy(pts, step):
    if len(pts) <= step: return None, None
    (d, v), (_, p) = pts[-1], pts[-1 - step]
    return d, round((v / p - 1) * 100, 1)

def main(out):
    today = dt.date.today()
    s3 = (today - dt.timedelta(days=3 * 366)).isoformat()
    rows, missing = [], []
    prefetch([f"{c}{s}" for c in STATES for s in ("UR", "NA", "ICLAIMS", "STHPI", "BPPRIV")]
             + ["UNRATE", "PAYEMS", "USSTHPI"], s3)
    for code, name in STATES.items():
        r = {"code": code, "fips": FIPS[code], "name": name}
        ur = series(f"{code}UR", s3)
        if ur:
            r["ur"] = ur[-1][1]; r["ur_date"] = mon(ur[-1][0])
            r["ur_prior"], r["ur_prior_date"] = prior_month(ur)
        else: missing.append(f"{code}UR")
        na = series(f"{code}NA", s3)
        d, v = yoy(na, 12)
        if d: r["jobs_yoy"] = v; r["jobs_date"] = mon(d); r["jobs_level"] = round(na[-1][1] * 1000)
        else: missing.append(f"{code}NA")
        ic = series(f"{code}ICLAIMS", s3)
        if ic:
            d0, v0 = ic[-1]; r["claims"] = int(v0); r["claims_date"] = d0
            target = dt.date.fromisoformat(d0) - dt.timedelta(days=364)
            prior = min(ic, key=lambda t: abs(dt.date.fromisoformat(t[0]) - target))
            if abs(dt.date.fromisoformat(prior[0]) - target).days <= 4:
                r["claims_prior"] = int(prior[1]); r["claims_chg"] = round((v0 / prior[1] - 1) * 100, 1) if prior[1] else None
        else: missing.append(f"{code}ICLAIMS")
        hp = series(f"{code}STHPI", s3)
        d, v = yoy(hp, 4)
        if d: r["hpi_yoy"] = v; r["hpi_date"] = qtr(d)
        else: missing.append(f"{code}STHPI")
        bp = series(f"{code}BPPRIV", s3)
        if len(bp) >= 24:
            last12 = sum(v for _, v in bp[-12:]); prev12 = sum(v for _, v in bp[-24:-12])
            r["permits_12m"] = int(last12); r["permits_chg"] = round((last12 / prev12 - 1) * 100, 1) if prev12 else None
            r["permits_date"] = mon(bp[-12][0]) + "–" + mon(bp[-1][0])
        else: missing.append(f"{code}BPPRIV")
        rows.append(r)
    # National figures for the same month/quarter as the state figures, so comparisons line up.
    from collections import Counter
    def common(key):
        c = Counter(r.get(key) for r in rows if r.get(key)); return c.most_common(1)[0][0] if c else None
    def upto(pts, label, fmt):
        keep = [t for t in pts if fmt(t[0]) == label]
        return pts[:pts.index(keep[-1]) + 1] if keep else pts
    us = {"code": "US", "name": "United States"}
    u = upto(series("UNRATE", s3), common("ur_date"), mon); us["ur"] = u[-1][1]; us["ur_date"] = mon(u[-1][0]); us["ur_prior"], us["ur_prior_date"] = prior_month(u)
    d, v = yoy(upto(series("PAYEMS", s3), common("jobs_date"), mon), 12); us["jobs_yoy"] = v; us["jobs_date"] = mon(d)
    d, v = yoy(upto(series("USSTHPI", s3), common("hpi_date"), qtr), 4); us["hpi_yoy"] = v; us["hpi_date"] = qtr(d)
    rows.append(us)
    json.dump({"rows": rows, "meta": {"built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "missing": missing}}, open(out, "w"))
    print(f"wrote {out}: {len(rows)} rows; missing: {missing}")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/state_data.json")
