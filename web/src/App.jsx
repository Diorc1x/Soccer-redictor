import { useCallback, useEffect, useMemo, useState } from "react";
import "./App.css";

const DATA_URL = import.meta.env.VITE_DATA_URL || "./predictions.json";
const CACHE_KEY = "pitchpulse_predictions_v1";

const LEAGUES = [
  "All",
  "Premier League",
  "UEFA Champions League",
  "La Liga",
  "Serie A",
  "Bundesliga",
  "Ligue 1",
];

function FormBadges({ form }) {
  if (!form || form === "N/A") return <span className="muted">Form N/A</span>;
  return (
    <span className="form-row">
      {form.slice(-5).split("").map((ch, i) => (
        <span key={i} className={`form-dot form-${ch.toLowerCase()}`}>
          {ch}
        </span>
      ))}
    </span>
  );
}

export default function App() {
  const [data, setData] = useState(() => {
    try {
      const cached = localStorage.getItem(CACHE_KEY);
      return cached ? JSON.parse(cached) : null;
    } catch {
      return null;
    }
  });
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [tab, setTab] = useState("matches");
  const [league, setLeague] = useState("All");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState(null);

  const loadData = useCallback(async () => {
    setRefreshing(true);
    try {
      const res = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const json = await res.json();
      setData(json);
      setOffline(false);
      try {
        localStorage.setItem(CACHE_KEY, JSON.stringify(json));
      } catch {
        // Ignore storage quota errors
      }
    } catch {
      setOffline(true);
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const matches = useMemo(() => {
    if (!data?.matches) return [];
    const q = search.trim().toLowerCase();
    return data.matches.filter((m) => {
      const okLeague = league === "All" || m.league === league;
      const okSearch =
        !q ||
        m.home_team.toLowerCase().includes(q) ||
        m.away_team.toLowerCase().includes(q) ||
        m.league.toLowerCase().includes(q);
      return okLeague && okSearch;
    });
  }, [data, league, search]);

  const scorers = useMemo(() => {
    if (!data?.top_goal_scorers) return [];
    const q = search.trim().toLowerCase();
    return data.top_goal_scorers.filter((s) => {
      const okLeague = league === "All" || s.league === league;
      const okSearch =
        !q ||
        s.player.toLowerCase().includes(q) ||
        s.team.toLowerCase().includes(q) ||
        s.opponent.toLowerCase().includes(q);
      return okLeague && okSearch;
    });
  }, [data, league, search]);

  if (!data) {
    return (
      <div className="loading">
        {offline
          ? "You appear to be offline. Connect once to download today's predictions."
          : "Loading live soccer predictions..."}
      </div>
    );
  }

  const updated = new Date(data.generated_at_utc).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>PitchPulse AI</h1>
          <p className="subtitle">
            {data.total_matches} Matches • Updated {updated}
            {offline ? " (Offline Cache)" : ""}
          </p>
        </div>
        <button className="refresh-btn" onClick={loadData} disabled={refreshing}>
          {refreshing ? "..." : "↻ Refresh"}
        </button>
      </header>

      <div className="controls">
        <input
          className="search"
          type="search"
          placeholder="Search team or player..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="pills">
          {LEAGUES.map((l) => (
            <button
              key={l}
              className={`pill ${league === l ? "active" : ""}`}
              onClick={() => setLeague(l)}
            >
              {l === "UEFA Champions League" ? "UCL" : l}
            </button>
          ))}
        </div>
      </div>

      <main className="content">
        {tab === "matches" ? (
          matches.length === 0 ? (
            <p className="empty">No upcoming matches match your filter.</p>
          ) : (
            matches.map((m) => {
              const p = m.probabilities;
              const isOpen = openId === m.id;
              const kickoff = m.kickoff_utc
                ? new Date(m.kickoff_utc).toLocaleString([], {
                    weekday: "short",
                    hour: "numeric",
                    minute: "2-digit",
                  })
                : "";

              return (
                <article
                  key={m.id}
                  className="card"
                  onClick={() => setOpenId(isOpen ? null : m.id)}
                >
                  <div className="card-meta">
                    <span className="league-tag">{m.league}</span>
                    <span className="kickoff">{kickoff}</span>
                  </div>

                  <div className="matchup">
                    <div className="team">
                      {m.home_logo && (
                        <img
                          src={m.home_logo}
                          alt=""
                          onError={(e) => (e.currentTarget.style.display = "none")}
                        />
                      )}
                      <div>
                        <strong>{m.home_team}</strong>
                        <div className="subrow">
                          <span className="rank">#{m.home_rank}</span>
                          <FormBadges form={m.home_form} />
                        </div>
                      </div>
                    </div>

                    <div className="score-box">
                      <span className="proj-label">PROJ</span>
                      <span className="proj-score">{p.projected_score}</span>
                    </div>

                    <div className="team team-right">
                      <div>
                        <strong>{m.away_team}</strong>
                        <div className="subrow subrow-right">
                          <FormBadges form={m.away_form} />
                          <span className="rank">#{m.away_rank}</span>
                        </div>
                      </div>
                      {m.away_logo && (
                        <img
                          src={m.away_logo}
                          alt=""
                          onError={(e) => (e.currentTarget.style.display = "none")}
                        />
                      )}
                    </div>
                  </div>

                  <div className="prob-bar">
                    <div style={{ width: `${p.home_win_pct}%` }} className="bar-h" />
                    <div style={{ width: `${p.draw_pct}%` }} className="bar-d" />
                    <div style={{ width: `${p.away_win_pct}%` }} className="bar-a" />
                  </div>
                  <div className="prob-labels">
                    <span>Home {p.home_win_pct}%</span>
                    <span>Draw {p.draw_pct}%</span>
                    <span>Away {p.away_win_pct}%</span>
                  </div>

                  <div className="pick-row">
                    <span className={`conf conf-${m.confidence.toLowerCase()}`}>
                      {m.confidence} • {m.prediction} ({m.prediction_pct}%)
                    </span>
                    <span className="mini-stats">
                      O2.5: {p.over_25_pct}% • BTTS: {p.btts_pct}%
                    </span>
                  </div>

                  {isOpen && (
                    <div className="details">
                      <div className="detail-grid">
                        <div>
                          <span className="muted">Expected Goals (xG)</span>
                          <p>
                            {p.expected_goals_home} – {p.expected_goals_away}
                          </p>
                        </div>
                        <div>
                          <span className="muted">Lineups</span>
                          <p>{m.lineups_confirmed ? "Confirmed XI" : "Projected"}</p>
                        </div>
                        <div>
                          <span className="muted">Head-to-Head</span>
                          <p>{m.h2h_note || "N/A"}</p>
                        </div>
                      </div>

                      {m.top_scorers?.length > 0 && (
                        <div className="section">
                          <h4>Top Anytime Goal Scorers</h4>
                          {m.top_scorers.map((s, idx) => (
                            <div key={idx} className="scorer-mini">
                              <span>
                                <strong>{s.player}</strong>
                                {s.pen_taker ? " [PK]" : ""}{" "}
                                <span className="muted">({s.team})</span>
                              </span>
                              <span className="pct">{s.anytime_pct}% ({s.lambda} xG)</span>
                            </div>
                          ))}
                        </div>
                      )}

                      {(m.home_injuries?.length > 0 || m.away_injuries?.length > 0) && (
                        <div className="section">
                          <h4>Key Injury / Availability Flags</h4>
                          {[...m.home_injuries, ...m.away_injuries].map((inj, idx) => (
                            <p key={idx} className="injury-item">• {inj}</p>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </article>
              );
            })
          )
        ) : (
          <div className="scorer-list">
            {scorers.map((s, i) => (
              <div key={i} className="card scorer-card">
                <div className="rank-num">#{i + 1}</div>
                <div className="scorer-info">
                  <strong>
                    {s.player} {s.pen_taker && <span className="pk-badge">PK</span>}
                  </strong>
                  <p className="muted">
                    {s.team} vs {s.opponent} • {s.league}
                  </p>
                  <p className="muted">
                    Season: {s.season_goals}G{s.season_xg != null ? ` (${s.season_xg} xG)` : ""}
                  </p>
                </div>
                <div className="scorer-odds">
                  <div className="big-pct">{s.anytime_pct}%</div>
                  <div className="muted">{s.lambda} λ</div>
                </div>
              </div>
            ))}
          </div>
        )}

        <footer className="disclaimer">
          Statistical projections for informational and sports analytics purposes only.
        </footer>
      </main>

      <nav className="bottom-nav">
        <button
          className={tab === "matches" ? "active" : ""}
          onClick={() => setTab("matches")}
        >
          ⚽ Matches ({matches.length})
        </button>
        <button
          className={tab === "scorers" ? "active" : ""}
          onClick={() => setTab("scorers")}
        >
          🎯 Goal Scorers ({scorers.length})
        </button>
      </nav>
    </div>
  );
}