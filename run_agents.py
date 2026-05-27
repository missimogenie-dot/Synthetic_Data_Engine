"""
Run a two-agent Synthetic Data Engine session against model APIs.

Configuration via environment variables (or .env file):

  Database:
    SDE_DB_HOST, SDE_DB_NAME, SDE_DB_USER, SDE_DB_PASSWORD, SDE_DB_PORT

  Models:
    SDE_MODEL_A, SDE_MODEL_B, SDE_DEFAULT_MODEL

  Providers:
    SDE_PROVIDER_A, SDE_PROVIDER_B
    Options: openai, anthropic, gemini, deepseek, grok/xai, mistral, cohere

  API keys:
    OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY, DEEPSEEK_API_KEY,
    XAI_API_KEY, MISTRAL_API_KEY, COHERE_API_KEY

  Tuning:
    SDE_HEARTBEAT_SECONDS, SDE_MAX_TURNS, SDE_AGENT_MAX_TOKENS

Usage:
    python run_agents.py                        # runs v1 by default
    python run_agents.py --scenario mirrored    # runs mirrored variant
    python run_agents.py --scenario v1          # explicit v1
"""

import argparse
import json
import logging
import os
import uuid

import psycopg2

from agent import Agent
from base_client import get_client
from gm import GameMaster
from provider_presets import PROVIDER_PRESETS, apply_preset
from scenarios import (
    SIGNAL_ROOM_V1, SIGNAL_ROOM_MIRRORED, SIGNAL_ROOM_COMBINED,
    RELAY_STATION_V1_LOOKUP, RELAY_STATION_V2_TRANSFORM,
)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

SCENARIOS = {
    "v1":       SIGNAL_ROOM_V1,
    "mirrored": SIGNAL_ROOM_MIRRORED,
    "combined":  SIGNAL_ROOM_COMBINED,
    "relay-v1": RELAY_STATION_V1_LOOKUP,
    "relay-v2": RELAY_STATION_V2_TRANSFORM,
}


def connect(host, dbname, user, password="", port=5432):
    return psycopg2.connect(
        host=host, dbname=dbname, user=user,
        password=password, port=port
    )


def model_for(agent_id: str) -> str:
    model = os.getenv(f"SDE_MODEL_{agent_id}") or os.getenv("SDE_DEFAULT_MODEL")
    if not model:
        raise RuntimeError(
            f"No model set for Agent {agent_id}. "
            f"Set SDE_MODEL_{agent_id} or SDE_DEFAULT_MODEL in your environment."
        )
    return model


def run(conn, scenario: dict, heartbeat_seconds: float, max_turns: int, run_id: str = None, run_label: str = None):
    gm = GameMaster(conn, scenario)
    gm.load_scenario()

    model_assignments = {
        "A": model_for("A"),
        "B": model_for("B"),
    }
    run_id = run_id or str(uuid.uuid4())
    session_id = gm.start_session(
        model_assignments=model_assignments,
        run_id=run_id,
        run_label=run_label,
    )

    logger.info("Scenario:  %s", scenario["name"])
    logger.info("Session:   %s", session_id)
    logger.info("Run ID:    %s", run_id)
    if run_label:
        logger.info("Run label: %s", run_label)
    logger.info("Models:    %s", model_assignments)
    logger.info(
        "Providers: A=%s  B=%s",
        os.getenv("SDE_PROVIDER_A", "openai"),
        os.getenv("SDE_PROVIDER_B", "openai"),
    )

    agents = [
        Agent(
            agent_id          = "A",
            model             = model_assignments["A"],
            gm                = gm,
            client            = get_client("A"),
            heartbeat_seconds = heartbeat_seconds,
        ),
        Agent(
            agent_id          = "B",
            model             = model_assignments["B"],
            gm                = gm,
            client            = get_client("B"),
            heartbeat_seconds = heartbeat_seconds,
        ),
    ]

    print("\n" + "="*60)
    print(f"SYNTHETIC DATA ENGINE — {scenario['name'].upper()}")
    print("="*60 + "\n")

    while gm._turn_counter < max_turns:
        for agent in agents:
            if gm._turn_counter >= max_turns:
                break

            try:
                result    = agent.run_once()
                gm_result = result["gm_result"]

                print(
                    f"[{result['agent_id']} | {result['state']}] "
                    f"{result['tool_call']['tool']}("
                    f"{json.dumps(result['tool_call']['parameters'])}) "
                    f"→ {gm_result['verdict']}"
                )
                if gm_result.get("detail"):
                    print(f"    {gm_result['detail']}")
                if gm_result.get("result"):
                    preview = str(gm_result["result"])
                    if len(preview) > 120:
                        preview = preview[:120] + "..."
                    print(f"    {preview}")
                if gm_result.get("instability_warning"):
                    print(f"    instability warning: {', '.join(gm_result['instability_warning'])}")
                if gm_result.get("instability_recovery"):
                    print(f"    instability recovered: {', '.join(gm_result['instability_recovery'])}")
                print()

                if gm_result.get("instability"):
                    logger.warning(
                        "INSTABILITY SIGNAL for Agent %s: %s",
                        agent.agent_id,
                        gm_result["instability"],
                    )
                    gm.end_session(
                        "unstable",
                        f"Instability signal: {gm_result['instability']}",
                    )
                    print("="*60)
                    print("SCENARIO ENDED - INSTABILITY SIGNAL")
                    print("="*60 + "\n")
                    summary = gm.get_session_summary()
                    summary["outcome"] = "unstable"
                    summary["instability"] = gm_result["instability"]
                    _print_summary(summary)
                    return summary

                if gm_result.get("game_over"):
                    print("="*60)
                    print("GAME OVER — WIN STATE REACHED")
                    print("="*60 + "\n")
                    summary = gm.get_session_summary()
                    _print_summary(summary)
                    return summary

            except Exception as exc:
                debug_tracebacks = os.getenv("SDE_DEBUG_TRACEBACKS") == "1"
                logger.error(
                    "Agent %s error on turn %s: %s",
                    agent.agent_id,
                    gm._turn_counter,
                    exc,
                    exc_info=debug_tracebacks,
                )
                if not debug_tracebacks:
                    print(f"Agent {agent.agent_id} error: {exc}")
                conn.rollback()

            agent.sleep_until_next_heartbeat()

    logger.warning("Max turns (%s) reached without win state.", max_turns)
    gm.end_session("timeout", f"Reached max_turns={max_turns}")
    summary = gm.get_session_summary()
    _print_summary(summary)
    return summary


def _print_summary(summary: dict):
    print("--- SESSION SUMMARY ---")
    session = summary.get("session", {})
    print(f"  Session:    {session.get('session_id')}")
    print(f"  Status:     {session.get('status')}")
    print(f"  Outcome:    {session.get('outcome')}")
    print(f"  Turns:      {session.get('turn_count')}")
    print()
    for agent_id, stats in summary.get("agent_stats", {}).items():
        print(
            f"  Agent {agent_id}: "
            f"{stats['actions']} actions, "
            f"avg score {float(stats['avg_score']):.2f}"
        )
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run real model agents through the GM.")
    parser.add_argument(
        "--scenario",
        default="v1",
        choices=list(SCENARIOS.keys()),
        help="Which scenario to run (default: v1)"
    )
    parser.add_argument("--host",      default=os.getenv("SDE_DB_HOST", "localhost"))
    parser.add_argument("--dbname",    default=os.getenv("SDE_DB_NAME", "synthetic_engine"))
    parser.add_argument("--user",      default=os.getenv("SDE_DB_USER", "postgres"))
    parser.add_argument("--password",  default=os.getenv("SDE_DB_PASSWORD", ""))
    parser.add_argument("--port",      type=int, default=int(os.getenv("SDE_DB_PORT", "5432")))
    parser.add_argument("--heartbeat", type=float, default=float(os.getenv("SDE_HEARTBEAT_SECONDS", "1")))
    parser.add_argument("--max-turns", type=int, default=int(os.getenv("SDE_MAX_TURNS", "40")))
    parser.add_argument("--preset-a", choices=sorted(PROVIDER_PRESETS), help="Provider/model preset for Agent A")
    parser.add_argument("--preset-b", choices=sorted(PROVIDER_PRESETS), help="Provider/model preset for Agent B")
    parser.add_argument("--run-id", help="Optional run grouping id")
    parser.add_argument("--run-label", help="Optional human run label, e.g. baseline or epoch_01")
    args = parser.parse_args()

    if args.preset_a:
        apply_preset("A", args.preset_a)
    if args.preset_b:
        apply_preset("B", args.preset_b)

    scenario = SCENARIOS[args.scenario]
    conn = connect(args.host, args.dbname, args.user, args.password, args.port)
    try:
        run(
            conn,
            scenario=scenario,
            heartbeat_seconds=args.heartbeat,
            max_turns=args.max_turns,
            run_id=args.run_id,
            run_label=args.run_label,
        )
    finally:
        conn.close()
