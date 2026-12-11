import json
import math
from datetime import date, datetime, timedelta, timezone
import requests

LEAGUES = {
    "eng.1": "Premier League",
    "uefa.champions": "UEFA Champions League",
    "esp.1": "La Liga",
    "ita.1": "Serie A",
    "ger.1": "Bundesliga",
    "fra.1": "Ligue 1",
}

HEADERS = {"User-Agent": "SoccerPredictorApp/1.0"}


def safe_get_json(url, params=None):
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f"  [Warning] Could not fetch {url}: {e}")
    return {}


def poisson_pmf(k, lam):
    return (math.exp(-lam) * (lam ** k)) / math.factorial(k)


def dixon_coles_tau(h, a, lam_h, lam_a, rho=-0.08):
    """Adjusts low-scoring soccer outcomes (0-0, 1-0, 0-1, 1-1) for realistic draw rates."""
    if h == 0 and a == 0:
        return max(0.1, 1.0 - lam_h * lam_a * rho)
    if h == 0 and a == 1:
        return max(0.1, 1.0 + lam_h * rho)
    if h == 1 and a == 0:
        return max(0.1, 1.0 + lam_a * rho)
    if h == 1 and a == 1:
        return max(0.1, 1.0 - rho)
    return 1.0


def compute_match_probs(lam_home, lam_away, max_goals=8):
    """Dixon-Coles adjusted Poisson probabilities for W/D/L, O2.5, BTTS, and scoreline."""
    home_win = draw = away_win = over_25 = btts = total_p = 0.0
    best_score = ("1-1", 0.0)

    for h in range(max_goals + 1):
        p_h = poisson_pmf(h, lam_home)
        for a in range(max_goals + 1):
            p = p_h * poisson_pmf(a, lam_away) * dixon_coles_tau(h, a, lam_home, lam_away)
            total_p += p
            if h > a:
                home_win += p
            elif h == a:
                draw += p
            else:
                away_win += p
            if h + a >= 3:
                over_25 += p
            if h >= 1 and a >= 1:
                btts += p
            if p > best_score[1]:
                best_score = (f"{h}-{a}", p)

    norm = total_p or 1.0
    return {
        "home_win_pct": round(100 * home_win / norm, 1),
        "draw_pct": round(100 * draw / norm, 1),
        "away_win_pct": round(100 * away_win / norm, 1),
        "over_25_pct": round(100 * over_25 / norm, 1),
        "btts_pct": round(100 * btts / norm, 1),
        "projected_score": best_score[0],
        "expected_goals_home": round(lam_home, 2),
        "expected_goals_away": round(lam_away, 2),
    }


def form_multiplier(form_str):
    """Gentle recent-form nudge (0.90..1.10) to avoid double-counting full-season table."""
    if not form_str:
        return 1.0
    pts = {"W": 3, "D": 1, "L": 0}
    recent = form_str[-5:]
    earned = sum(pts.get(ch.upper(), 1) for ch in recent)
    max_pts = len(recent) * 3 or 1
    return round(0.90 + 0.20 * (earned / max_pts), 3)


def fetch_league_standings(league_code):
    """Pull live standings with Bayesian shrinkage for small sample sizes."""
    url = f"https://site.api.espn.com/apis/v2/sports/soccer/{league_code}/standings"
    data = safe_get_json(url)
    raw_teams = {}
    children = data.get("children", [])
    if not children:
        return {}, 1.35

    total_gf = total_gp = 0.0
    for group in children:
        for entry in group.get("standings", {}).get("entries", []):
            tid = str(entry.get("team", {}).get("id", ""))
            stats = {s.get("name"): s.get("value") for s in entry.get("stats", [])}
            gp = float(stats.get("gamesPlayed") or 0)
            gf = float(stats.get("pointsFor") if stats.get("pointsFor") is not None else (stats.get("goalsFor") or 0))
            ga = float(stats.get("pointsAgainst") if stats.get("pointsAgainst") is not None else (stats.get("goalsAgainst") or 0))
            rank = int(stats.get("rank") or 10)
            pts = int(stats.get("points") or 0)
            raw_teams[tid] = {"gp": gp, "gf": gf, "ga": ga, "rank": rank, "points": pts}
            total_gf += gf
            total_gp += gp

    avg_gpg = max((total_gf / total_gp) if total_gp > 0 else 1.35, 0.9)

    # Apply Bayesian shrinkage (prior weight = 3 games of league average)
    teams = {}
    prior = 3.0
    for tid, s in raw_teams.items():
        gp = s["gp"]
        teams[tid] = {
            "gp": gp,
            "gf_pg": (s["gf"] + prior * avg_gpg) / (gp + prior),
            "ga_pg": (s["ga"] + prior * avg_gpg) / (gp + prior),
            "total_gf": max(s["gf"], 1.0),
            "rank": s["rank"],
            "points": s["points"],
        }
    return teams, avg_gpg


def fetch_fpl_data():
    """Official free Premier League player xG, goals, minutes, penalties & injury reports."""
    data = safe_get_json("https://fantasy.premierleague.com/api/bootstrap-static/")
    if not data:
        return {}, {}
    team_map = {t["id"]: t["name"].lower() for t in data.get("teams", [])}
    players_by_team = {}
    injuries_by_team = {}

    for p in data.get("elements", []):
        tname = team_map.get(p["team"], "")
        status = p.get("status", "a")
        chance = p.get("chance_of_playing_next_round")
        news = p.get("news", "")
        minutes = int(p.get("minutes") or 0)
        xg = float(p.get("expected_goals") or 0)
        goals = int(p.get("goals_scored") or 0)
        name = f"{p.get('first_name', '')} {p.get('second_name', '')}".strip()

        if status in ("i", "s", "u") or (status == "d" and chance is not None and chance <= 50):
            if minutes >= 180 or goals >= 1:
                injuries_by_team.setdefault(tname, []).append(f"{name} ({news or status.upper()})")
            continue

        if minutes >= 270 and (xg > 0.5 or goals >= 1):
            per90 = ((goals * 0.40 + xg * 0.60) / minutes) * 90.0
            players_by_team.setdefault(tname, []).append({
                "name": name,
                "goals": goals,
                "xg": round(xg, 2),
                "rate_per_90": round(per90, 3),
                "pen_taker": p.get("penalties_order") == 1,
            })

    for t in players_by_team:
        players_by_team[t].sort(key=lambda x: x["rate_per_90"], reverse=True)
    return players_by_team, injuries_by_team


def match_fpl_team(espn_name, fpl_dict):
    low = espn_name.lower()
    for key in fpl_dict:
        if key in low or low in key:
            return fpl_dict[key]
    aliases = {
        "manchester united": "man utd",
        "manchester city": "man city",
        "tottenham hotspur": "spurs",
        "nottingham forest": "nott'm forest",
        "wolverhampton wanderers": "wolves",
        "newcastle united": "newcastle",
    }
    mapped = aliases.get(low)
    return fpl_dict.get(mapped, []) if mapped else []


def fetch_espn_team_scorers(league_code, team_id, team_total_gf, team_gp):
    """Pull live season goal scorers for non-EPL teams (UCL, La Liga, Serie A, Bundesliga, Ligue 1)."""
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{league_code}/teams/{team_id}/roster"
    data = safe_get_json(url)
    scorers = []
    for athlete in data.get("athletes", []):
        name = athlete.get("displayName", "")
        pos = athlete.get("position", {}).get("abbreviation", "")
        if pos == "G":
            continue
        # Extract goals & appearances from ESPN roster statistics if present
        goals = apps = 0
        for cat in athlete.get("statistics", {}).get("splits", {}).get("categories", []):
            for st in cat.get("stats", []):
                if st.get("name") == "totalGoals":
                    goals = int(float(st.get("value") or 0))
                elif st.get("name") in ("appearances", "gamesPlayed"):
                    apps = int(float(st.get("value") or 0))
        if goals >= 2:
            eff_apps = max(apps, team_gp * 0.6, 3.0)
            scorers.append({
                "name": name,
                "goals": goals,
                "xg": None,
                "goal_share": min(0.45, goals / max(team_total_gf, 1.0)),
                "rate_per_90": round(goals / eff_apps, 3),
                "pen_taker": False,
            })
    scorers.sort(key=lambda x: (x["goals"], x["rate_per_90"]), reverse=True)
    return scorers[:3]


def fetch_espn_summary_extras(league_code, event_id, home_id, away_id):
    """Accurately attribute H2H wins using team IDs + check confirmed lineups."""
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{league_code}/summary"
    data = safe_get_json(url, params={"event": event_id})
    h2h_home_edge = 0.0
    h2h_note = "No recent H2H data"
    lineups_confirmed = False

    h_wins = a_wins = draws = 0
    for grp in data.get("headToHeadGames", []):
        grp_team_id = str(grp.get("team", {}).get("id", ""))
        for g in grp.get("events", [])[:5]:
            result = (g.get("gameResult") or "").upper()  # W, L, D from grp_team's perspective
            if grp_team_id == home_id:
                if result == "W":
                    h_wins += 1
                elif result == "L":
                    a_wins += 1
                elif result == "D":
                    draws += 1
            elif grp_team_id == away_id:
                if result == "W":
                    a_wins += 1
                elif result == "L":
                    h_wins += 1
                elif result == "D":
                    draws += 1
        if (h_wins + a_wins + draws) > 0:
            break  # Only count one perspective so we don't double-count

    total_h2h = h_wins + a_wins + draws
    if total_h2h > 0:
        h2h_home_edge = ((h_wins - a_wins) / total_h2h) * 0.10
        h2h_note = f"Last {total_h2h} H2H: {h_wins}W-{draws}D-{a_wins}L"

    rosters = data.get("rosters", [])
    if rosters and any(r.get("roster") for r in rosters):
        lineups_confirmed = True

    return h2h_home_edge, h2h_note, lineups_confirmed


def build_predictions():
    print("Fetching live 2026-27 soccer data across UCL & Europe's Top 5 Leagues...\n")
    start = date.today().strftime("%Y%m%d")
    end = (date.today() + timedelta(days=3)).strftime("%Y%m%d")

    fpl_players, fpl_injuries = fetch_fpl_data()
    all_matches = []
    top_scorers_board = []

    for code, league_name in LEAGUES.items():
        standings, avg_gpg = fetch_league_standings(code)
        sb_url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/scoreboard"
        seen_ids = set()
        events = []
        for d_offset in [None, 0, 1, 2, 3]:
            p = None if d_offset is None else {"dates": (date.today() + timedelta(days=d_offset)).strftime("%Y%m%d")}
            sb = safe_get_json(sb_url, params=p)
            for e in sb.get("events", []):
                if e.get("id") not in seen_ids:
                    seen_ids.add(e.get("id"))
                    events.append(e)
        if not events:
            continue

        print(f"Scanning {league_name}: {len(events)} fixtures found")

        for ev in events:
            if ev.get("status", {}).get("type", {}).get("state") == "post":
                continue

            comp = ev.get("competitions", [{}])[0]
            competitors = comp.get("competitors", [])
            if len(competitors) < 2:
                continue

            home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
            away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

            h_id, a_id = str(home["team"]["id"]), str(away["team"]["id"])
            h_name, a_name = home["team"]["displayName"], away["team"]["displayName"]
            h_logo, a_logo = home["team"].get("logo", ""), away["team"].get("logo", "")
            h_form, a_form = home.get("form", ""), away.get("form", "")

            h_stats = standings.get(h_id, {"gp": 10, "gf_pg": avg_gpg, "ga_pg": avg_gpg, "total_gf": 15.0, "rank": 10})
            a_stats = standings.get(a_id, {"gp": 10, "gf_pg": avg_gpg, "ga_pg": avg_gpg, "total_gf": 15.0, "rank": 10})

            h_att = h_stats["gf_pg"] / avg_gpg
            h_def = h_stats["ga_pg"] / avg_gpg
            a_att = a_stats["gf_pg"] / avg_gpg
            a_def = a_stats["ga_pg"] / avg_gpg

            h2h_edge, h2h_note, lineups_confirmed = fetch_espn_summary_extras(code, ev["id"], h_id, a_id)

            h_inj = match_fpl_team(h_name, fpl_injuries) if code == "eng.1" else []
            a_inj = match_fpl_team(a_name, fpl_injuries) if code == "eng.1" else []
            h_inj_mult = max(0.86, 1.0 - 0.025 * len(h_inj))
            a_inj_mult = max(0.86, 1.0 - 0.025 * len(a_inj))

            lam_home = max(0.35, min(3.5, avg_gpg * h_att * a_def * 1.11 * form_multiplier(h_form) * h_inj_mult + h2h_edge))
            lam_away = max(0.30, min(3.3, avg_gpg * a_att * h_def * 0.92 * form_multiplier(a_form) * a_inj_mult - h2h_edge))

            probs = compute_match_probs(lam_home, lam_away)
            best_outcome = max(
                [(f"{h_name} Win", probs["home_win_pct"]), ("Draw", probs["draw_pct"]), (f"{a_name} Win", probs["away_win_pct"])],
                key=lambda x: x[1],
            )
            confidence = "High" if best_outcome[1] >= 58 else ("Medium" if best_outcome[1] >= 46 else "Low")

            # Goal Scorer Projections across ALL 6 competitions (no double-counting)
            match_scorers = []
            for tid, team_name, opp_name, team_lam, t_stats in [
                (h_id, h_name, a_name, lam_home, h_stats),
                (a_id, a_name, h_name, lam_away, a_stats),
            ]:
                if code == "eng.1":
                    candidates = match_fpl_team(team_name, fpl_players)[:3]
                else:
                    candidates = fetch_espn_team_scorers(code, tid, t_stats["total_gf"], t_stats["gp"])

                for pl in candidates:
                    # Normalize player rate against team's baseline scoring rate, then scale by matchup lambda
                    team_base = max(t_stats["gf_pg"], 0.8)
                    share_lam = team_lam * min(0.45, pl["rate_per_90"] / team_base)
                    blended_lam = (0.55 * share_lam + 0.45 * pl["rate_per_90"]) * (1.07 if pl.get("pen_taker") else 1.0)
                    player_lam = round(min(blended_lam, team_lam * 0.72), 2)
                    anytime_pct = round((1.0 - math.exp(-player_lam)) * 100, 1)

                    scorer_obj = {
                        "player": pl["name"],
                        "team": team_name,
                        "opponent": opp_name,
                        "league": league_name,
                        "lambda": player_lam,
                        "anytime_pct": anytime_pct,
                        "season_goals": pl["goals"],
                        "season_xg": pl.get("xg"),
                        "pen_taker": pl.get("pen_taker", False),
                    }
                    match_scorers.append(scorer_obj)
                    top_scorers_board.append(scorer_obj)

            match_scorers.sort(key=lambda x: x["anytime_pct"], reverse=True)

            all_matches.append({
                "id": ev["id"],
                "league": league_name,
                "kickoff_utc": ev.get("date", ""),
                "home_team": h_name,
                "away_team": a_name,
                "home_logo": h_logo,
                "away_logo": a_logo,
                "home_rank": h_stats["rank"],
                "away_rank": a_stats["rank"],
                "home_form": h_form or "N/A",
                "away_form": a_form or "N/A",
                "h2h_note": h2h_note,
                "lineups_confirmed": lineups_confirmed,
                "home_injuries": h_inj[:4],
                "away_injuries": a_inj[:4],
                "prediction": best_outcome[0],
                "prediction_pct": best_outcome[1],
                "confidence": confidence,
                "probabilities": probs,
                "top_scorers": match_scorers[:4],
            })

    all_matches.sort(key=lambda x: (-x["prediction_pct"], x["kickoff_utc"]))
    top_scorers_board.sort(key=lambda x: x["anytime_pct"], reverse=True)

    output = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_matches": len(all_matches),
        "matches": all_matches,
        "top_goal_scorers": top_scorers_board[:20],
    }

    with open("predictions.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    with open("web/public/predictions.json", "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print(f"\nDONE! Saved {len(all_matches)} match predictions to predictions.json\n")
    print("=== TOP MATCH PREDICTIONS (NEXT 3 DAYS) ===")
    for m in all_matches[:8]:
        p = m["probabilities"]
        print(
            f"[{m['league']}] {m['home_team']} vs {m['away_team']} -> "
            f"{m['prediction']} ({m['prediction_pct']}% | {m['confidence']}) | "
            f"Proj: {p['projected_score']} | O2.5: {p['over_25_pct']}% | {m['h2h_note']}"
        )

    if top_scorers_board:
        print("\n=== TOP ANYTIME GOAL SCORERS (ALL LEAGUES) ===")
        for s in top_scorers_board[:8]:
            pk = " [PK]" if s["pen_taker"] else ""
            print(f"  [{s['league']}] {s['player']}{pk} ({s['team']} vs {s['opponent']}) -> {s['lambda']} xG | {s['anytime_pct']}% Anytime")


if __name__ == "__main__":
    build_predictions()