import os
from datetime import date, timedelta
import requests
from dotenv import load_dotenv

load_dotenv()
FD_KEY = os.getenv("FOOTBALL_DATA_KEY")

print("=== 1. football-data.org (2026-27 Official Fixtures) ===")
today = date.today().isoformat()
next_3_days = (date.today() + timedelta(days=3)).isoformat()

fd_resp = requests.get(
    "https://api.football-data.org/v4/matches",
    headers={"X-Auth-Token": FD_KEY},
    params={"dateFrom": today, "dateTo": next_3_days},
    timeout=15,
)

if fd_resp.status_code == 200:
    matches = fd_resp.json().get("matches", [])
    print(f"SUCCESS! Found {len(matches)} upcoming matches (next 3 days):")
    for m in matches[:6]:
        comp = m["competition"]["name"]
        home = m["homeTeam"]["name"]
        away = m["awayTeam"]["name"]
        kickoff = m["utcDate"][:16].replace("T", " ")
        print(f"  [{comp}] {home} vs {away} ({kickoff} UTC)")
else:
    print("football-data.org error:", fd_resp.status_code, fd_resp.text)

print("\n=== 2. ESPN Live JSON (2026-27 Premier League & UCL) ===")
for code, label in [("eng.1", "Premier League"), ("uefa.champions", "Champions League")]:
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/scoreboard"
    r = requests.get(url, timeout=15)
    if r.status_code == 200:
        events = r.json().get("events", [])
        print(f"SUCCESS! {label}: {len(events)} live/current fixtures returned.")
        for e in events[:3]:
            print(f"  {e['name']} | Status: {e['status']['type']['shortDetail']}")
    else:
        print(f"ESPN {label} error:", r.status_code)