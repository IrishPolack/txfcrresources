# Legislative Action Hub

Four tabs in one static page (`index.html`): **Legislative Tracker**, **Legislative Scorecard**, **Public Testimony**, **Contact Your Representatives**. All data is static JSON in `data/`, refreshed by GitHub Actions.

| File | Writes | Source |
|---|---|---|
| `update_bills.py` | `data/bills.json` | Congress.gov API, Open States |
| `update_roster.py` | `data/roster.json` | congress-legislators, Open States |
| `update_scorecard.py` | `data/scorecard.json` | Congress.gov, House Clerk and Senate.gov roll-call XML, congress-legislators, Open States |
| `update_hearings.py` | `data/hearings.json` | Congress.gov committee meetings, Open States events |

Secrets: `CONGRESS_API_KEY`, `OPENSTATES_API_KEY`. Run order: roster, then scorecard (it needs the ids the roster now records). Federal roll calls are fetched incrementally (up to 120 per chamber per run), so history fills in over several runs.

Notes: the scorecard shows records as published, with no ratings. Testimony procedures are summarized from official Texas Legislature pages and differ by committee, so each hearing links to its official notice.
