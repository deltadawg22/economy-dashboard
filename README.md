# Economy Check-Up

A plain-English, weekly-updated check-up of the U.S. economy, housing market and job market.

**Live site:** https://deltadawg22.github.io/economy-dashboard/

- `index.html` — the page (no build step).
- `data/indicators.json` — latest value, year-ago value and a short explanation for each of the 11 signs.
- `data/history.json` — about two years of readings for the trend charts.
- `data/summary.json` — the plain-English synopsis at the top.
- `data/meta.json` — when the data was last refreshed.

The data files are refreshed every Thursday by a scheduled Claude task from official sources (U.S. Labor Department/BLS, Census Bureau, Freddie Mac, Treasury and S&P Case-Shiller via FRED, and the Mortgage Bankers Association). Color zones are rough rules of thumb, not official cutoffs. Not financial advice.
