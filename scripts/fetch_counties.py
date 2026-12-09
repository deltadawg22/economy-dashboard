"""Build county-level economic snapshots for the state zoom view.

Run: python3 scripts/fetch_counties.py
Writes:
  data/counties/XX.json   one file per state (website loads these on demand)
  data/county_data.json   all counties in one file (for the Claude dashboard)

Sources (downloaded fresh each run):
  BLS Local Area Unemployment Statistics, county file (la.data.64.County):
      unemployment rate (measure 03) and number employed (measure 05), not seasonally adjusted
  Zillow Home Value Index, county, middle tier, smoothed & seasonally adjusted (ZHVI)
  Census Bureau Building Permits Survey, county year-to-date files (coYYMMy.txt)
"""
import csv, io, json, os, sys, time, urllib.request, datetime as dt
from collections import defaultdict

UA = {"User-Agent": "Mozilla/5.0 (economy-dashboard research; contact noreply@anthropic.com)"}
ST = {"01":"AL","02":"AK","04":"AZ","05":"AR","06":"CA","08":"CO","09":"CT","10":"DE","11":"DC","12":"FL","13":"GA","15":"HI","16":"ID","17":"IL","18":"IN","19":"IA","20":"KS","21":"KY","22":"LA","23":"ME","24":"MD","25":"MA","26":"MI","27":"MN","28":"MS","29":"MO","30":"MT","31":"NE","32":"NV","33":"NH","34":"NJ","35":"NM","36":"NY","37":"NC","38":"ND","39":"OH","40":"OK","41":"OR","42":"PA","44":"RI","45":"SC","46":"SD","47":"TN","48":"TX","49":"UT","50":"VT","51":"VA","53":"WA","54":"WV","55":"WI","56":"WY"}
PNAMES = {}
MON = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]

def get(url, tries=3):
    for a in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                return r.read()
        except Exception as e:
            if a == tries - 1: raise
            time.sleep(5 * (a + 1))

def laus():
    """{fips5: {(year, month): {'ur': x, 'emp': y}}} for the last ~3 years."""
    min_year = dt.date.today().year - 2
    out = defaultdict(dict)
    raw = get("https://download.bls.gov/pub/time.series/la/la.data.64.County").decode("utf-8", "replace")
    for line in raw.splitlines()[1:]:
        p = line.split("\t")
        if len(p) < 4: continue
        sid, year, period, value = p[0].strip(), p[1].strip(), p[2].strip(), p[3].strip()
        if not year.isdigit() or int(year) < min_year or period == "M13" or not period.startswith("M"): continue
        measure = sid[-2:]
        if measure not in ("03", "05"): continue
        try: v = float(value)
        except ValueError: continue
        fips = sid[5:10]
        out[fips].setdefault((int(year), int(period[1:])), {})["ur" if measure == "03" else "emp"] = v
    return out

def year_ago(series, ym):
    """Same month a year earlier; if missing (e.g. Oct 2025, not collected in the shutdown), nearest earlier, then later."""
    y, m = ym
    for off in (0, -1, 1):
        mm = m + off; yy = y - 1
        if mm < 1: mm += 12; yy -= 1
        if mm > 12: mm -= 12; yy += 1
        if (yy, mm) in series: return (yy, mm)
    return None

def zhvi():
    raw = get("https://files.zillowstatic.com/research/public_csvs/zhvi/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv").decode("utf-8")
    rd = csv.reader(io.StringIO(raw)); head = next(rd)
    dates = head[9:]; out = {}
    for r in rd:
        fips = r[7].zfill(2) + r[8].zfill(3)
        vals = r[9:]
        idx = max((i for i, v in enumerate(vals) if v), default=None)
        if idx is None or idx < 12 or not vals[idx - 12]: continue
        v, p = float(vals[idx]), float(vals[idx - 12])
        out[fips] = {"full_name": r[2], "home_value": round(v), "home_yoy": round((v / p - 1) * 100, 1),
                     "home_date": MON[int(dates[idx][5:7]) - 1] + " " + dates[idx][:4]}
    return out

def permits():
    """Year-to-date units authorized, latest available month vs same period a year earlier."""
    today = dt.date.today()
    for back in range(1, 6):
        y, m = today.year, today.month - back
        while m < 1: m += 12; y -= 1
        try:
            cur = get(f"https://www2.census.gov/econ/bps/County/co{str(y)[2:]}{m:02d}y.txt", tries=1).decode("latin-1")
            prev = get(f"https://www2.census.gov/econ/bps/County/co{str(y-1)[2:]}{m:02d}y.txt", tries=2).decode("latin-1")
            if cur.startswith("Survey") and prev.startswith("Survey"): break  # missing files come back as an HTML page

        except Exception:
            continue
    else:
        return {}, None
    def parse(txt):
        d = {}
        global PNAMES
        for r in csv.reader(io.StringIO(txt)):
            if len(r) < 17 or not r[0].strip().isdigit(): continue
            try: units = sum(int(r[i]) for i in (7, 10, 13, 16))
            except ValueError: continue
            d[r[1].zfill(2) + r[2].zfill(3)] = units
            PNAMES[r[1].zfill(2) + r[2].zfill(3)] = " ".join(r[5].split())
        return d
    c, p = parse(cur), parse(prev)
    period = f"Jan–{MON[m-1]} {y}" if m > 1 else f"Jan {y}"
    out = {}
    for f, u in c.items():
        o = {"permits_ytd": u}
        if p.get(f): o["permits_chg"] = round((u / p[f] - 1) * 100, 1)
        out[f] = o
    return out, period

def main():
    shapes_dir = "data/county_shapes"
    names = {}
    for fn in os.listdir(shapes_dir):
        for s in json.load(open(os.path.join(shapes_dir, fn)))["rows"]:
            names[s["fips"]] = s["name"]
    L = laus(); Z = zhvi(); P, pperiod = permits()
    by_state = defaultdict(list); missing = 0
    for fips, name in sorted(names.items()):
        st = ST.get(fips[:2])
        if not st: continue
        row = {"fips": fips, "name": name, "state": st}
        s = L.get(fips, {})
        ur_months = sorted(k for k, v in s.items() if "ur" in v)
        if ur_months:
            ym = ur_months[-1]; row["ur"] = s[ym]["ur"]; row["ur_date"] = f"{MON[ym[1]-1]} {ym[0]}"
            pa = year_ago({k: v for k, v in s.items() if "ur" in v}, ym)
            if pa: row["ur_prior"] = s[pa]["ur"]; row["ur_prior_date"] = f"{MON[pa[1]-1]} {pa[0]}"
            if "emp" in s[ym]:
                row["emp"] = int(s[ym]["emp"])
                pe = year_ago({k: v for k, v in s.items() if "emp" in v}, ym)
                if pe and s[pe]["emp"]:
                    row["emp_yoy"] = round((s[ym]["emp"] / s[pe]["emp"] - 1) * 100, 1); row["emp_prior_date"] = f"{MON[pe[1]-1]} {pe[0]}"
        else:
            missing += 1
        z = dict(Z.get(fips, {})); zname = z.pop("full_name", None)
        row["name"] = (PNAMES.get(fips) or zname or name).replace(" (Independent City)", " city")
        row.update(z)
        if fips in P: row.update(P[fips]); row["permits_period"] = pperiod
        by_state[st].append(row)
    os.makedirs("data/counties", exist_ok=True)
    built = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    allrows = []
    for st, rows in by_state.items():
        json.dump({"rows": rows, "meta": {"built": built}}, open(f"data/counties/{st}.json", "w"), separators=(",", ":"))
        allrows += rows
    json.dump({"rows": allrows, "meta": {"built": built}}, open("data/county_data.json", "w"), separators=(",", ":"))
    print(f"counties: {len(allrows)}; no unemployment data: {missing}; with home values: {sum('home_value' in r for r in allrows)}; with permits: {sum('permits_ytd' in r for r in allrows)} ({pperiod})")

if __name__ == "__main__":
    main()
