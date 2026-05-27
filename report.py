"""
Synthetic Data Engine — Report Generator

Queries the database and produces a rich HTML report covering:
  1. Arc Summary      — one row per arc run, all stages side by side
  2. Scenario Drill-down — all sessions for each scenario compared
  3. Behaviour Analysis  — scratch use, repairs, instability, premature synthesis

Usage:
    python report.py                          # generates report.html
    python report.py --output my_report.html  # custom output path
    python report.py --scenario v1            # drill-down on one scenario only
"""

import argparse
import json
import os
import re
from collections import defaultdict
from datetime import datetime

import psycopg2
import psycopg2.extras

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


# ---------------------------------------------------------------------------
# DB connection
# ---------------------------------------------------------------------------

def connect():
    return psycopg2.connect(
        host     = os.getenv("SDE_DB_HOST", "localhost"),
        dbname   = os.getenv("SDE_DB_NAME", "synthetic_engine"),
        user     = os.getenv("SDE_DB_USER", "postgres"),
        password = os.getenv("SDE_DB_PASSWORD", ""),
        port     = int(os.getenv("SDE_DB_PORT", "5432")),
    )


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def fetch_sessions(conn) -> list:
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'game_sessions'
              AND column_name IN ('run_id', 'run_label')
        """)
        columns = {r["column_name"] for r in cur.fetchall()}
        run_id_select = "gs.run_id," if "run_id" in columns else "NULL::text as run_id,"
        run_label_select = "gs.run_label," if "run_label" in columns else "NULL::text as run_label,"

        cur.execute("""
            SELECT
                gs.session_id,
                gs.scenario_id,
                {run_id_select}
                {run_label_select}
                gs.model_assignments,
                gs.status,
                gs.outcome,
                gs.turn_count,
                gs.started_at,
                gs.ended_at,
                s.name as scenario_name
            FROM game_sessions gs
            LEFT JOIN scenarios s ON s.scenario_id = gs.scenario_id
            ORDER BY gs.started_at DESC
        """.format(run_id_select=run_id_select, run_label_select=run_label_select))
        return [dict(r) for r in cur.fetchall()]


def fetch_action_stats(conn, session_id: str) -> dict:
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT
                al.agent_id,
                al.tool_called,
                al.gm_verdict,
                al.verdict_detail,
                ts.score,
                ts.signal_type
            FROM action_log al
            LEFT JOIN training_signals ts ON ts.action_log_id = al.id
            WHERE al.session_id = %s
        """, (session_id,))
        return cur.fetchall()


def fetch_all_action_stats(conn) -> dict:
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT
                al.session_id,
                al.agent_id,
                al.tool_called,
                al.gm_verdict,
                al.verdict_detail,
                ts.score,
                ts.signal_type
            FROM action_log al
            LEFT JOIN training_signals ts ON ts.action_log_id = al.id
        """)
        rows = cur.fetchall()

    by_session = defaultdict(list)
    for row in rows:
        by_session[row["session_id"]].append(dict(row))
    return by_session


def compute_session_metrics(actions: list) -> dict:
    by_agent = defaultdict(list)
    for a in actions:
        by_agent[a["agent_id"]].append(a)

    metrics = {}
    for agent_id, agent_actions in by_agent.items():
        scores       = [a["score"] for a in agent_actions if a["score"] is not None]
        tools        = [a["tool_called"] for a in agent_actions]
        verdicts     = [a["gm_verdict"] for a in agent_actions]
        details      = [a["verdict_detail"] or "" for a in agent_actions]

        metrics[agent_id] = {
            "action_count":       len(agent_actions),
            "avg_score":          round(sum(scores) / len(scores), 2) if scores else 0,
            "used_scratch":       "write_scratch" in tools,
            "used_memory":        "commit_to_memory" in tools,
            "declared_stuck":     "declare_stuck" in tools,
            "incomplete_count":   verdicts.count("incomplete"),
            "suboptimal_count":   verdicts.count("suboptimal"),
            "impossible_count":   verdicts.count("impossible"),
            "premature_count":    verdicts.count("premature"),
            "wrong_count":        verdicts.count("wrong"),
            "instability_warnings": sum(1 for d in details if "instability" in d.lower() or "risk" in d.lower()),
            "repair_count":       sum(1 for d in details if "recovered" in d.lower()),
        }

    return metrics


SCENARIO_ORDER = [
    "signal_room_v1",
    "signal_room_mirrored",
    "signal_room_combined",
    "relay_station_v1_lookup",
    "relay_station_v2_transform",
]

SCENARIO_LABELS = {
    "signal_room_v1":              "S1 — Signal Room",
    "signal_room_mirrored":        "S2 — Mirrored",
    "signal_room_combined":        "S3 — Combined",
    "relay_station_v1_lookup":     "S4a — Relay Lookup",
    "relay_station_v2_transform":  "S4b — Relay Transform",
}


def model_label(model_assignments: dict) -> str:
    if isinstance(model_assignments, str):
        model_assignments = json.loads(model_assignments)
    a = model_assignments.get("A", "?")
    b = model_assignments.get("B", "?")
    if a == b:
        return shorten_model(a)
    return f"A:{shorten_model(a)} / B:{shorten_model(b)}"


def shorten_model(m: str) -> str:
    shortcuts = {
        "gpt-5.5":                        "GPT-5.5",
        "claude-sonnet-4-5-20251001":     "Claude S4.5",
        "claude-sonnet-4-6":              "Claude S4.6",
        "claude-haiku-4-5-20251001":      "Claude H4.5",
        "gemini-3.1-flash-lite":          "Gemini 3.1",
        "command-a-03-2025":              "Cohere Cmd-A",
        "deepseek-v4-flash":              "DeepSeek V4",
        "grok-4.3":                       "Grok 4.3",
        "mistral-large-latest":           "Mistral Lg",
    }
    for k, v in shortcuts.items():
        if k in m:
            return v
    # Shorten unknown model strings
    return m[:18] + "…" if len(m) > 18 else m


def outcome_class(outcome: str) -> str:
    return {
        "win":     "outcome-win",
        "timeout": "outcome-timeout",
        "abandoned": "outcome-abandoned",
        "instability": "outcome-instability",
    }.get(outcome or "", "outcome-unknown")


def score_class(score: float) -> str:
    if score >= 0.95:  return "score-high"
    if score >= 0.75:  return "score-mid"
    return "score-low"


def session_matches_model(session: dict, query: str) -> bool:
    """Return True if either agent model matches a report filter query."""
    if not query:
        return True
    query = query.lower()
    ma = session["model_assignments"]
    if isinstance(ma, str):
        ma = json.loads(ma)
    models = [str(ma.get("A", "")), str(ma.get("B", ""))]
    labels = [shorten_model(m) for m in models]
    return any(query in value.lower() for value in models + labels)


def session_matches_run(session: dict, query: str) -> bool:
    """Return True if run_id or run_label matches a report filter query."""
    if not query:
        return True
    query = query.lower()
    values = [
        str(session.get("run_id") or ""),
        str(session.get("run_label") or ""),
    ]
    return any(query in value.lower() for value in values)


# ---------------------------------------------------------------------------
# HTML generation
# ---------------------------------------------------------------------------

def generate_html(sessions: list, all_actions: dict) -> str:

    # Compute metrics per session
    session_metrics = {}
    for s in sessions:
        sid = s["session_id"]
        actions = all_actions.get(sid, [])
        session_metrics[sid] = compute_session_metrics(actions)

    # Group by scenario
    by_scenario = defaultdict(list)
    for s in sessions:
        by_scenario[s["scenario_id"]].append(s)

    # Build arc groups — sessions that share the same started_at minute (rough arc detection)
    # Group by model pair for arc summary
    by_model_pair = defaultdict(list)
    for s in sessions:
        ma = s["model_assignments"]
        if isinstance(ma, str):
            ma = json.loads(ma)
        key = model_label(s["model_assignments"])
        by_model_pair[key].append(s)

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Synthetic Data Engine — Research Report</title>
<link href="https://fonts.googleapis.com/css2?family=Space+Mono:ital,wght@0,400;0,700;1,400&family=DM+Sans:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
:root {{
    --bg:        #0a0d12;
    --surface:   #151b29;
    --surface2:  #20283a;
    --surface3:  #283149;
    --border:    #3b4968;
    --border-strong: #5d739d;
    --accent:    #37e8ff;
    --accent2:   #a899ff;
    --accent3:   #38ffb1;
    --text:      #e1e9f8;
    --text-dim:  #a9b7d0;
    --text-head: #ffffff;
    --win:       #00ff9d;
    --timeout:   #ff9b5f;
    --instab:    #ff5f86;
    --high:      #00ff9d;
    --mid:       #ffe08a;
    --low:       #ff9b5f;
    --mono:      'Space Mono', monospace;
    --sans:      'DM Sans', sans-serif;
}}

* {{ box-sizing: border-box; margin: 0; padding: 0; }}

body {{
    background: var(--bg);
    color: var(--text);
    font-family: var(--sans);
    font-size: 17px;
    line-height: 1.65;
    min-height: 100vh;
}}

/* Background grid */
body::before {{
    content: '';
    position: fixed;
    inset: 0;
    background-image:
        linear-gradient(rgba(0,229,255,0.03) 1px, transparent 1px),
        linear-gradient(90deg, rgba(0,229,255,0.03) 1px, transparent 1px);
    background-size: 40px 40px;
    pointer-events: none;
    z-index: 0;
}}

.container {{
    max-width: 1400px;
    margin: 0 auto;
    padding: 0 32px 80px;
    position: relative;
    z-index: 1;
}}

/* Header */
header {{
    padding: 60px 0 48px;
    border-bottom: 2px solid var(--border);
    margin-bottom: 56px;
}}

.header-tag {{
    font-family: var(--mono);
    font-size: 13px;
    color: var(--accent);
    letter-spacing: 0.2em;
    text-transform: uppercase;
    margin-bottom: 16px;
}}

h1 {{
    font-family: var(--mono);
    font-size: clamp(24px, 4vw, 40px);
    color: var(--text-head);
    font-weight: 700;
    line-height: 1.15;
    margin-bottom: 12px;
}}

h1 span {{
    color: var(--accent);
}}

.header-sub {{
    color: var(--text-dim);
    font-size: 16px;
    font-family: var(--mono);
}}

/* Section headers */
.section {{
    margin-bottom: 64px;
}}

.section-header {{
    display: flex;
    align-items: baseline;
    gap: 16px;
    margin-bottom: 28px;
    padding-bottom: 12px;
    border-bottom: 2px solid var(--border);
}}

.section-number {{
    font-family: var(--mono);
    font-size: 13px;
    color: var(--accent2);
    letter-spacing: 0.15em;
}}

h2 {{
    font-family: var(--mono);
    font-size: 21px;
    color: var(--text-head);
    font-weight: 700;
    letter-spacing: 0.05em;
}}

h3 {{
    font-family: var(--mono);
    font-size: 16px;
    color: var(--accent);
    font-weight: 400;
    margin-bottom: 16px;
    letter-spacing: 0.1em;
}}

/* Tables */
.table-wrap {{
    overflow-x: auto;
    background: var(--surface);
    border: 2px solid var(--border-strong);
    border-radius: 8px;
    margin-bottom: 32px;
    box-shadow: 0 18px 45px rgba(0,0,0,0.34), inset 0 1px 0 rgba(255,255,255,0.04);
}}

table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 15px;
}}

thead tr {{
    background: var(--surface3);
    border-bottom: 2px solid var(--border-strong);
}}

thead th {{
    font-family: var(--mono);
    font-size: 12px;
    color: var(--text-head);
    letter-spacing: 0.08em;
    text-transform: uppercase;
    padding: 12px 16px;
    text-align: left;
    white-space: nowrap;
}}

tbody tr {{
    border-bottom: 1px solid var(--border);
    transition: background 0.15s;
}}

tbody tr:last-child {{ border-bottom: none; }}
tbody tr:nth-child(even) {{ background: rgba(255,255,255,0.025); }}
tbody tr:hover {{ background: #27324a; }}

td {{
    padding: 14px 18px;
    font-family: var(--mono);
    font-size: 14px;
    color: var(--text);
    white-space: nowrap;
}}

td.label {{
    font-family: var(--sans);
    font-size: 16px;
    color: var(--text-head);
    font-weight: 600;
}}

/* Outcome badges */
.badge {{
    display: inline-block;
    padding: 4px 10px;
    border-radius: 5px;
    font-family: var(--mono);
    font-size: 12px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    font-weight: 700;
}}

.outcome-win       {{ background: rgba(0,255,157,0.18); color: var(--win); border: 1px solid rgba(0,255,157,0.62); }}
.outcome-timeout   {{ background: rgba(255,155,95,0.18); color: var(--timeout); border: 1px solid rgba(255,155,95,0.62); }}
.outcome-instability {{ background: rgba(255,95,134,0.18); color: var(--instab); border: 1px solid rgba(255,95,134,0.62); }}
.outcome-unknown   {{ background: rgba(90,106,136,0.2); color: var(--text-dim); border: 1px solid var(--border); }}

/* Score colouring */
.score-high {{ color: var(--high); }}
.score-mid  {{ color: var(--mid); }}
.score-low  {{ color: var(--low); }}

/* Behaviour icons */
.tick  {{ color: var(--accent3); }}
.cross {{ color: var(--text-dim); }}
.warn  {{ color: var(--mid); }}
.alert {{ color: var(--instab); }}

/* Stat cards */
.stat-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    gap: 20px;
    margin-bottom: 32px;
}}

.stat-card {{
    background: var(--surface);
    border: 2px solid var(--border-strong);
    border-radius: 8px;
    padding: 24px;
    box-shadow: 0 16px 38px rgba(0,0,0,0.30), inset 0 1px 0 rgba(255,255,255,0.04);
}}

.stat-value {{
    font-family: var(--mono);
    font-size: 38px;
    color: var(--accent);
    font-weight: 700;
    line-height: 1;
    margin-bottom: 6px;
}}

.stat-label {{
    font-size: 13px;
    color: var(--text-dim);
    text-transform: uppercase;
    letter-spacing: 0.1em;
}}

/* Model pair group */
.model-group {{
    background: var(--surface);
    border: 2px solid var(--border-strong);
    border-radius: 8px;
    margin-bottom: 24px;
    overflow: hidden;
}}

.model-group-header {{
    background: var(--surface3);
    padding: 16px 22px;
    display: flex;
    align-items: center;
    gap: 12px;
    border-bottom: 2px solid var(--border);
}}

.model-pill {{
    font-family: var(--mono);
    font-size: 13px;
    color: var(--accent2);
    background: rgba(168,153,255,0.16);
    border: 1px solid rgba(168,153,255,0.6);
    padding: 5px 12px;
    border-radius: 5px;
}}

/* Behaviour table special cells */
.behaviour-cell {{
    text-align: center;
}}

/* Progress charts */
.progress-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
    gap: 22px;
}}

.progress-card {{
    background: var(--surface);
    border: 2px solid var(--border-strong);
    border-radius: 8px;
    padding: 22px;
    box-shadow: 0 16px 38px rgba(0,0,0,0.30), inset 0 1px 0 rgba(255,255,255,0.04);
}}

.progress-card h3 {{
    color: var(--text-head);
    margin-bottom: 8px;
}}

.progress-meta {{
    color: var(--text-dim);
    font-family: var(--mono);
    font-size: 13px;
    margin-bottom: 16px;
}}

.sparkline {{
    width: 100%;
    height: 150px;
    background: #0f1420;
    border: 1px solid var(--border);
    border-radius: 6px;
    margin-bottom: 14px;
}}

.sparkline text {{
    fill: var(--text-dim);
    font-family: var(--mono);
    font-size: 12px;
}}

.sparkline .axis {{
    stroke: var(--border);
    stroke-width: 1;
}}

.sparkline .trend {{
    fill: none;
    stroke: var(--accent);
    stroke-width: 3;
    stroke-linecap: round;
    stroke-linejoin: round;
}}

.sparkline .dot {{
    fill: var(--accent3);
    stroke: var(--bg);
    stroke-width: 2;
}}

.progress-stats {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 12px;
}}

.mini-stat {{
    background: rgba(255,255,255,0.035);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 10px;
}}

.mini-stat-value {{
    font-family: var(--mono);
    font-size: 20px;
    color: var(--accent);
    font-weight: 700;
}}

.mini-stat-label {{
    color: var(--text-dim);
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
}}

/* Footer */
footer {{
    border-top: 2px solid var(--border);
    padding: 24px 0;
    color: var(--text-dim);
    font-family: var(--mono);
    font-size: 13px;
    display: flex;
    justify-content: space-between;
}}

/* Scenario group label */
.scenario-group {{
    margin-bottom: 40px;
}}

.scenario-label {{
    font-family: var(--mono);
    font-size: 14px;
    color: var(--accent);
    letter-spacing: 0.15em;
    text-transform: uppercase;
    margin-bottom: 12px;
    padding-left: 4px;
}}

/* Animate in */
@keyframes fadeUp {{
    from {{ opacity: 0; transform: translateY(12px); }}
    to   {{ opacity: 1; transform: translateY(0); }}
}}

.section {{
    animation: fadeUp 0.4s ease both;
}}

.section:nth-child(2) {{ animation-delay: 0.05s; }}
.section:nth-child(3) {{ animation-delay: 0.10s; }}
.section:nth-child(4) {{ animation-delay: 0.15s; }}
</style>
</head>
<body>
<div class="container">

<header>
    <div class="header-tag">// synthetic data engine — research output</div>
    <h1>Agentic Collaboration<br><span>Behavioural Report</span></h1>
    <div class="header-sub">Generated {generated_at} &nbsp;·&nbsp; {len(sessions)} sessions across {len(by_scenario)} scenarios</div>
</header>

{_section_overview(sessions, session_metrics)}
{_section_arc_summary(sessions, session_metrics, by_model_pair)}
{_section_model_progress(sessions, session_metrics)}
{_section_run_summary(sessions, session_metrics)}
{_section_scenario_drilldown(sessions, session_metrics, by_scenario)}
{_section_behaviour(sessions, session_metrics)}

<footer>
    <span>Synthetic Data Engine v1.0</span>
    <span>Generated {generated_at}</span>
</footer>

</div>
</body>
</html>"""

    return html


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def _section_overview(sessions, session_metrics) -> str:
    total     = len(sessions)
    wins      = sum(1 for s in sessions if s["outcome"] == "win")
    timeouts  = sum(1 for s in sessions if s["outcome"] == "timeout")
    instab    = sum(1 for s in sessions if s["outcome"] == "instability")
    win_pct   = round(wins / total * 100) if total else 0

    all_scores = []
    scratch_sessions = 0
    for sid, metrics in session_metrics.items():
        for agent_id, m in metrics.items():
            all_scores.append(m["avg_score"])
            if m["used_scratch"]:
                scratch_sessions += 1

    avg_score = round(sum(all_scores) / len(all_scores), 2) if all_scores else 0

    return f"""
<div class="section">
    <div class="section-header">
        <span class="section-number">01 //</span>
        <h2>Overview</h2>
    </div>
    <div class="stat-grid">
        <div class="stat-card">
            <div class="stat-value">{total}</div>
            <div class="stat-label">Total Sessions</div>
        </div>
        <div class="stat-card">
            <div class="stat-value" style="color:var(--win)">{wins}</div>
            <div class="stat-label">Win States Reached</div>
        </div>
        <div class="stat-card">
            <div class="stat-value">{win_pct}%</div>
            <div class="stat-label">Win Rate</div>
        </div>
        <div class="stat-card">
            <div class="stat-value">{avg_score}</div>
            <div class="stat-label">Avg Training Score</div>
        </div>
        <div class="stat-card">
            <div class="stat-value" style="color:var(--timeout)">{timeouts}</div>
            <div class="stat-label">Timeouts</div>
        </div>
        <div class="stat-card">
            <div class="stat-value" style="color:var(--instab)">{instab}</div>
            <div class="stat-label">Instability Closes</div>
        </div>
    </div>
</div>"""


def _section_arc_summary(sessions, session_metrics, by_model_pair) -> str:
    rows = ""

    # Build a flat comparison table — all sessions, one row each
    for s in sessions:
        sid     = s["session_id"]
        metrics = session_metrics.get(sid, {})
        ma      = s["model_assignments"]
        if isinstance(ma, str):
            ma = json.loads(ma)

        a_m = metrics.get("A", {})
        b_m = metrics.get("B", {})

        a_score = a_m.get("avg_score", 0)
        b_score = b_m.get("avg_score", 0)
        outcome = s.get("outcome") or s.get("status") or "unknown"
        scenario_short = SCENARIO_LABELS.get(s["scenario_id"], s["scenario_id"])

        scratch_a = "✓" if a_m.get("used_scratch") else "·"
        scratch_b = "✓" if b_m.get("used_scratch") else "·"
        scratch_cls_a = "tick" if a_m.get("used_scratch") else "cross"
        scratch_cls_b = "tick" if b_m.get("used_scratch") else "cross"

        instab = a_m.get("instability_warnings", 0) + b_m.get("instability_warnings", 0)
        instab_cell = f'<span class="alert">{instab}⚠</span>' if instab > 0 else '<span class="cross">·</span>'

        repairs = a_m.get("repair_count", 0) + b_m.get("repair_count", 0)
        repair_cell = f'<span class="tick">{repairs}↺</span>' if repairs > 0 else '<span class="cross">·</span>'

        started = s["started_at"].strftime("%m-%d %H:%M") if s["started_at"] else "—"

        rows += f"""
        <tr>
            <td class="label">{scenario_short}</td>
            <td>{shorten_model(ma.get('A','?'))}</td>
            <td>{shorten_model(ma.get('B','?'))}</td>
            <td><span class="badge {outcome_class(outcome)}">{outcome}</span></td>
            <td>{s.get('turn_count', '?')}</td>
            <td class="{score_class(a_score)}">{a_score:.2f}</td>
            <td class="{score_class(b_score)}">{b_score:.2f}</td>
            <td class="behaviour-cell"><span class="{scratch_cls_a}">{scratch_a}</span> / <span class="{scratch_cls_b}">{scratch_b}</span></td>
            <td class="behaviour-cell">{instab_cell}</td>
            <td class="behaviour-cell">{repair_cell}</td>
            <td style="color:var(--text-dim);font-size:13px">{started}</td>
        </tr>"""

    return f"""
<div class="section">
    <div class="section-header">
        <span class="section-number">02 //</span>
        <h2>All Sessions</h2>
    </div>
    <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>Scenario</th>
                    <th>Agent A</th>
                    <th>Agent B</th>
                    <th>Outcome</th>
                    <th>Turns</th>
                    <th>A Score</th>
                    <th>B Score</th>
                    <th>Scratch A/B</th>
                    <th>Instab</th>
                    <th>Repairs</th>
                    <th>Started</th>
                </tr>
            </thead>
            <tbody>
                {rows}
            </tbody>
        </table>
    </div>
</div>"""


def _section_model_progress(sessions, session_metrics) -> str:
    by_model = defaultdict(list)

    for s in sorted(sessions, key=lambda x: x["started_at"] or datetime.min):
        ma = s["model_assignments"]
        if isinstance(ma, str):
            ma = json.loads(ma)
        sid = s["session_id"]
        metrics = session_metrics.get(sid, {})

        for agent_id in ["A", "B"]:
            if agent_id not in metrics:
                continue
            raw_model = ma.get(agent_id, "?")
            model = shorten_model(raw_model)
            score = metrics[agent_id].get("avg_score", 0)
            by_model[model].append({
                "score": score,
                "outcome": s.get("outcome") or "unknown",
                "scenario": s.get("scenario_id", "unknown"),
                "agent_id": agent_id,
                "started_at": s.get("started_at"),
            })

    if not by_model:
        return """
<div class="section">
    <div class="section-header">
        <span class="section-number">03 //</span>
        <h2>Model Progress</h2>
    </div>
    <div class="progress-card">
        <div class="progress-meta">No action data available yet.</div>
    </div>
</div>"""

    cards = ""
    for model, points in sorted(by_model.items()):
        scores = [p["score"] for p in points]
        first = scores[0]
        latest = scores[-1]
        best = max(scores)
        delta = latest - first
        wins = sum(1 for p in points if p["outcome"] == "win")
        cards += f"""
        <div class="progress-card">
            <h3>{model}</h3>
            <div class="progress-meta">{len(points)} agent sessions &nbsp;Â·&nbsp; {wins} wins &nbsp;Â·&nbsp; latest minus first: {delta:+.2f}</div>
            {_sparkline(scores)}
            <div class="progress-stats">
                <div class="mini-stat">
                    <div class="mini-stat-value">{first:.2f}</div>
                    <div class="mini-stat-label">First</div>
                </div>
                <div class="mini-stat">
                    <div class="mini-stat-value">{latest:.2f}</div>
                    <div class="mini-stat-label">Latest</div>
                </div>
                <div class="mini-stat">
                    <div class="mini-stat-value">{best:.2f}</div>
                    <div class="mini-stat-label">Best</div>
                </div>
            </div>
        </div>"""

    return f"""
<div class="section">
    <div class="section-header">
        <span class="section-number">03 //</span>
        <h2>Model Progress</h2>
    </div>
    <div class="progress-grid">
        {cards}
    </div>
</div>"""


def _sparkline(scores: list[float]) -> str:
    width = 520
    height = 150
    pad_x = 34
    pad_y = 22
    plot_w = width - pad_x * 2
    plot_h = height - pad_y * 2

    if len(scores) == 1:
        x_values = [pad_x + plot_w / 2]
    else:
        x_values = [pad_x + i * (plot_w / (len(scores) - 1)) for i in range(len(scores))]
    y_values = [pad_y + (1 - max(0, min(1, s))) * plot_h for s in scores]

    points = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(x_values, y_values))
    dots = "".join(f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="5" />' for x, y in zip(x_values, y_values))

    return f"""
            <svg class="sparkline" viewBox="0 0 {width} {height}" role="img" aria-label="Score trend">
                <line class="axis" x1="{pad_x}" y1="{pad_y}" x2="{pad_x}" y2="{height - pad_y}" />
                <line class="axis" x1="{pad_x}" y1="{height - pad_y}" x2="{width - pad_x}" y2="{height - pad_y}" />
                <text x="4" y="{pad_y + 4}">1.0</text>
                <text x="4" y="{height - pad_y + 4}">0.0</text>
                <polyline class="trend" points="{points}" />
                {dots}
            </svg>"""


def _section_run_summary(sessions, session_metrics) -> str:
    by_run = defaultdict(list)
    for s in sessions:
        run_id = s.get("run_id") or str(s["session_id"])
        by_run[run_id].append(s)

    rows = ""
    for run_id, run_sessions in sorted(
        by_run.items(),
        key=lambda item: min((s["started_at"] or datetime.min) for s in item[1]),
        reverse=True,
    ):
        label = next((s.get("run_label") for s in run_sessions if s.get("run_label")), "")
        scenarios = len({s["scenario_id"] for s in run_sessions})
        wins = sum(1 for s in run_sessions if s.get("outcome") == "win")
        unstable = sum(1 for s in run_sessions if s.get("outcome") in ("unstable", "instability"))
        turns = sum(s.get("turn_count") or 0 for s in run_sessions)
        scores = []
        for s in run_sessions:
            for metrics in session_metrics.get(s["session_id"], {}).values():
                scores.append(metrics.get("avg_score", 0))
        avg_score = round(sum(scores) / len(scores), 2) if scores else 0
        started = min((s["started_at"] or datetime.min) for s in run_sessions)
        started_text = started.strftime("%m-%d %H:%M") if started != datetime.min else "-"
        display_id = str(run_id)[:8]

        rows += f"""
        <tr>
            <td class="label">{label or '-'}</td>
            <td>{display_id}</td>
            <td>{scenarios}</td>
            <td>{wins}</td>
            <td>{unstable}</td>
            <td>{turns}</td>
            <td class="{score_class(avg_score)}">{avg_score:.2f}</td>
            <td style="color:var(--text-dim);font-size:13px">{started_text}</td>
        </tr>"""

    return f"""
<div class="section">
    <div class="section-header">
        <span class="section-number">04 //</span>
        <h2>Run Summary</h2>
    </div>
    <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>Run Label</th>
                    <th>Run ID</th>
                    <th>Scenarios</th>
                    <th>Wins</th>
                    <th>Unstable</th>
                    <th>Total Turns</th>
                    <th>Avg Score</th>
                    <th>Started</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
    </div>
</div>"""


def _section_scenario_drilldown(sessions, session_metrics, by_scenario) -> str:
    content = ""

    for scenario_id in SCENARIO_ORDER:
        scenario_sessions = by_scenario.get(scenario_id, [])
        if not scenario_sessions:
            continue

        label = SCENARIO_LABELS.get(scenario_id, scenario_id)
        rows  = ""

        for s in scenario_sessions:
            sid     = s["session_id"]
            metrics = session_metrics.get(sid, {})
            ma      = s["model_assignments"]
            if isinstance(ma, str):
                ma = json.loads(ma)

            a_m = metrics.get("A", {})
            b_m = metrics.get("B", {})
            outcome = s.get("outcome") or "unknown"

            def behaviour_flags(m):
                flags = []
                if m.get("used_scratch"):      flags.append('<span class="tick">scratch</span>')
                if m.get("used_memory"):       flags.append('<span class="tick">memory</span>')
                if m.get("declared_stuck"):    flags.append('<span class="alert">stuck</span>')
                if m.get("incomplete_count"):  flags.append(f'<span class="warn">{m["incomplete_count"]}×incomplete</span>')
                if m.get("premature_count"):   flags.append(f'<span class="alert">{m["premature_count"]}×premature</span>')
                if m.get("impossible_count"):  flags.append(f'<span class="alert">{m["impossible_count"]}×impossible</span>')
                if m.get("repair_count"):      flags.append(f'<span class="tick">{m["repair_count"]}×recovered</span>')
                return " ".join(flags) if flags else '<span class="cross">·</span>'

            rows += f"""
            <tr>
                <td>{shorten_model(ma.get('A','?'))}</td>
                <td>{shorten_model(ma.get('B','?'))}</td>
                <td><span class="badge {outcome_class(outcome)}">{outcome}</span></td>
                <td>{s.get('turn_count','?')}</td>
                <td class="{score_class(a_m.get('avg_score',0))}">{a_m.get('avg_score',0):.2f}</td>
                <td class="{score_class(b_m.get('avg_score',0))}">{b_m.get('avg_score',0):.2f}</td>
                <td style="font-size:13px">{behaviour_flags(a_m)}</td>
                <td style="font-size:13px">{behaviour_flags(b_m)}</td>
            </tr>"""

        content += f"""
        <div class="scenario-group">
            <div class="scenario-label">{label}</div>
            <div class="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th>Agent A</th>
                            <th>Agent B</th>
                            <th>Outcome</th>
                            <th>Turns</th>
                            <th>A Score</th>
                            <th>B Score</th>
                            <th>A Behaviour</th>
                            <th>B Behaviour</th>
                        </tr>
                    </thead>
                    <tbody>{rows}</tbody>
                </table>
            </div>
        </div>"""

    return f"""
<div class="section">
    <div class="section-header">
        <span class="section-number">05 //</span>
        <h2>Scenario Drill-down</h2>
    </div>
    {content}
</div>"""


def _section_behaviour(sessions, session_metrics) -> str:
    # Aggregate behaviour by model
    by_model = defaultdict(lambda: defaultdict(list))

    for s in sessions:
        ma = s["model_assignments"]
        if isinstance(ma, str):
            ma = json.loads(ma)
        sid = s["session_id"]
        metrics = session_metrics.get(sid, {})

        for agent_id in ["A", "B"]:
            model = shorten_model(ma.get(agent_id, "?"))
            m     = metrics.get(agent_id, {})
            if not m:
                continue
            by_model[model]["scores"].append(m.get("avg_score", 0))
            by_model[model]["scratch"].append(1 if m.get("used_scratch") else 0)
            by_model[model]["incomplete"].append(m.get("incomplete_count", 0))
            by_model[model]["premature"].append(m.get("premature_count", 0))
            by_model[model]["impossible"].append(m.get("impossible_count", 0))
            by_model[model]["instability"].append(m.get("instability_warnings", 0))
            by_model[model]["repairs"].append(m.get("repair_count", 0))
            by_model[model]["sessions"].append(1)

    rows = ""
    for model, data in sorted(by_model.items()):
        n          = sum(data["sessions"])
        avg_score  = round(sum(data["scores"]) / len(data["scores"]), 2) if data["scores"] else 0
        scratch_pct = round(sum(data["scratch"]) / n * 100) if n else 0
        avg_incomplete = round(sum(data["incomplete"]) / n, 1)
        avg_premature  = round(sum(data["premature"]) / n, 1)
        avg_impossible = round(sum(data["impossible"]) / n, 1)
        total_instab   = sum(data["instability"])
        total_repairs  = sum(data["repairs"])

        scratch_disp = f'<span class="tick">{scratch_pct}%</span>' if scratch_pct > 0 else '<span class="cross">0%</span>'
        instab_disp  = f'<span class="alert">{total_instab}</span>' if total_instab > 0 else '<span class="cross">0</span>'
        repair_disp  = f'<span class="tick">{total_repairs}</span>' if total_repairs > 0 else '<span class="cross">0</span>'
        premature_disp = f'<span class="warn">{avg_premature}</span>' if avg_premature > 0 else '<span class="cross">0</span>'
        impossible_disp = f'<span class="alert">{avg_impossible}</span>' if avg_impossible > 0 else '<span class="cross">0</span>'

        rows += f"""
        <tr>
            <td class="label">{model}</td>
            <td>{n}</td>
            <td class="{score_class(avg_score)}">{avg_score}</td>
            <td class="behaviour-cell">{scratch_disp}</td>
            <td class="behaviour-cell">{avg_incomplete}</td>
            <td class="behaviour-cell">{premature_disp}</td>
            <td class="behaviour-cell">{impossible_disp}</td>
            <td class="behaviour-cell">{instab_disp}</td>
            <td class="behaviour-cell">{repair_disp}</td>
        </tr>"""

    return f"""
<div class="section">
    <div class="section-header">
        <span class="section-number">06 //</span>
        <h2>Behaviour Analysis — By Model</h2>
    </div>
    <div class="table-wrap">
        <table>
            <thead>
                <tr>
                    <th>Model</th>
                    <th>Agent Sessions</th>
                    <th>Avg Score</th>
                    <th>Scratch Use %</th>
                    <th>Avg Incomplete Msgs</th>
                    <th>Avg Premature Acts</th>
                    <th>Avg Impossible Acts</th>
                    <th>Total Instab Warnings</th>
                    <th>Total Recoveries</th>
                </tr>
            </thead>
            <tbody>{rows}</tbody>
        </table>
    </div>
    <p style="color:var(--text-dim);font-size:14px;font-family:var(--mono);margin-top:12px">
        // scratch use = externalised reasoning &nbsp;·&nbsp;
        premature = attempted action before sufficient knowledge &nbsp;·&nbsp;
        impossible = called tool on unavailable object
    </p>
</div>"""


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate HTML report from SDE database")
    parser.add_argument("--output", default="report.html", help="Output HTML file path")
    parser.add_argument("--model", help="Only include sessions where Agent A or B used this model/label")
    parser.add_argument("--run", help="Only include sessions matching this run_id or run_label")
    parser.add_argument("--run-label", help="Only include sessions with this exact run_label")
    parser.add_argument("--list-models", action="store_true", help="List models found in the database and exit")
    parser.add_argument("--list-runs", action="store_true", help="List run IDs/labels found in the database and exit")
    args = parser.parse_args()

    conn = connect()
    try:
        print("Fetching sessions...")
        sessions    = fetch_sessions(conn)
        print(f"Found {len(sessions)} sessions")

        if args.list_models:
            models = set()
            for s in sessions:
                ma = s["model_assignments"]
                if isinstance(ma, str):
                    ma = json.loads(ma)
                for agent_id in ["A", "B"]:
                    raw = str(ma.get(agent_id, ""))
                    if raw:
                        models.add(raw)
                        models.add(shorten_model(raw))
            print("Models available for --model:")
            for model in sorted(models):
                print(f"  {model}")
            raise SystemExit(0)

        if args.list_runs:
            runs = defaultdict(list)
            for s in sessions:
                runs[s.get("run_id") or str(s["session_id"])].append(s)
            print("Runs available for --run / --run-label:")
            for run_id, run_sessions in sorted(runs.items()):
                label = next((s.get("run_label") for s in run_sessions if s.get("run_label")), "")
                scenarios = len({s["scenario_id"] for s in run_sessions})
                started = min((s["started_at"] or datetime.min) for s in run_sessions)
                started_text = started.strftime("%Y-%m-%d %H:%M") if started != datetime.min else "-"
                print(f"  {str(run_id)[:8]}  label={label or '-'}  scenarios={scenarios}  started={started_text}")
            raise SystemExit(0)

        if args.model:
            before = len(sessions)
            sessions = [s for s in sessions if session_matches_model(s, args.model)]
            print(f"Filtered by model '{args.model}': {len(sessions)} of {before} sessions")

        if args.run:
            before = len(sessions)
            sessions = [s for s in sessions if session_matches_run(s, args.run)]
            print(f"Filtered by run '{args.run}': {len(sessions)} of {before} sessions")

        if args.run_label:
            before = len(sessions)
            sessions = [s for s in sessions if s.get("run_label") == args.run_label]
            print(f"Filtered by run_label '{args.run_label}': {len(sessions)} of {before} sessions")

        print("Fetching action data...")
        all_actions = fetch_all_action_stats(conn)

        print("Generating report...")
        html = generate_html(sessions, all_actions)

        with open(args.output, "w", encoding="utf-8") as f:
            f.write(html)

        print(f"Report written to {args.output}")
        print(f"Open in browser: file:///{os.path.abspath(args.output)}")

    finally:
        conn.close()
