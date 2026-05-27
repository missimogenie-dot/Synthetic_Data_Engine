"""
Arc Runner - Synthetic Data Engine

Runs all five scenarios in sequence with fresh agent instances each time.
Produces a comparative summary across the full arc.

Usage:
    python run_arc.py
    python run_arc.py --stop-on-fail
    python run_arc.py --repeat 10 --run-label epoch
"""

import argparse
import logging
import os
import uuid

import psycopg2

from agent import Agent
from base_client import get_client
from gm import GameMaster
from provider_presets import PROVIDER_PRESETS, apply_preset
from scenarios import (
    RELAY_STATION_V1_LOOKUP,
    RELAY_STATION_V2_TRANSFORM,
    SIGNAL_ROOM_COMBINED,
    SIGNAL_ROOM_MIRRORED,
    SIGNAL_ROOM_V1,
)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


logging.basicConfig(level=logging.INFO, format="%(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


ARC = [
    SIGNAL_ROOM_V1,
    SIGNAL_ROOM_MIRRORED,
    SIGNAL_ROOM_COMBINED,
    RELAY_STATION_V1_LOOKUP,
    RELAY_STATION_V2_TRANSFORM,
]


def connect():
    return psycopg2.connect(
        host=os.getenv("SDE_DB_HOST", "localhost"),
        dbname=os.getenv("SDE_DB_NAME", "synthetic_engine"),
        user=os.getenv("SDE_DB_USER", "postgres"),
        password=os.getenv("SDE_DB_PASSWORD", ""),
        port=int(os.getenv("SDE_DB_PORT", "5432")),
    )


def model_for(agent_id: str) -> str:
    model = os.getenv(f"SDE_MODEL_{agent_id}") or os.getenv("SDE_DEFAULT_MODEL")
    if not model:
        raise RuntimeError(
            f"No model set for Agent {agent_id}. "
            f"Set SDE_MODEL_{agent_id} or SDE_DEFAULT_MODEL in your environment."
        )
    return model


def run_scenario(
    conn,
    scenario: dict,
    heartbeat: float,
    max_turns: int,
    run_id: str,
    run_label: str = None,
) -> dict:
    """Run a single scenario and return its result summary."""
    gm = GameMaster(conn, scenario)
    gm.load_scenario()

    model_assignments = {
        "A": model_for("A"),
        "B": model_for("B"),
    }
    gm.start_session(
        model_assignments=model_assignments,
        run_id=run_id,
        run_label=run_label,
    )

    # Fresh agent instances every scenario: no carry-over.
    agents = [
        Agent(
            "A",
            model_assignments["A"],
            gm,
            client=get_client("A"),
            heartbeat_seconds=heartbeat,
        ),
        Agent(
            "B",
            model_assignments["B"],
            gm,
            client=get_client("B"),
            heartbeat_seconds=heartbeat,
        ),
    ]

    while gm._turn_counter < max_turns:
        for agent in agents:
            if gm._turn_counter >= max_turns:
                break

            try:
                result = agent.run_once()
                gm_result = result["gm_result"]

                print(
                    f"  [{result['agent_id']} | {result['state']}] "
                    f"{result['tool_call']['tool']} -> {gm_result['verdict']}"
                )
                if gm_result.get("instability_warning"):
                    print(f"    warning: {', '.join(gm_result['instability_warning'])}")
                if gm_result.get("instability_recovery"):
                    print(f"    recovered: {', '.join(gm_result['instability_recovery'])}")

                if gm_result.get("instability"):
                    signal = gm_result["instability"]
                    logger.warning(
                        "Instability signal in %s: Agent %s %s",
                        scenario["scenario_id"],
                        agent.agent_id,
                        signal,
                    )
                    gm.end_session("unstable", f"Instability signal: {signal}")
                    summary = gm.get_session_summary()
                    summary["outcome"] = "unstable"
                    summary["instability"] = signal
                    return summary

                if gm_result.get("game_over"):
                    summary = gm.get_session_summary()
                    summary["outcome"] = "win"
                    return summary

            except Exception as exc:
                debug_tracebacks = os.getenv("SDE_DEBUG_TRACEBACKS") == "1"
                logger.error("Agent %s error: %s", agent.agent_id, exc, exc_info=debug_tracebacks)
                if not debug_tracebacks:
                    print(f"  Agent {agent.agent_id} error: {exc}")
                conn.rollback()

            agent.sleep_until_next_heartbeat()

    gm.end_session("timeout", f"max_turns={max_turns}")
    summary = gm.get_session_summary()
    summary["outcome"] = "timeout"
    return summary


def print_arc_summary(results: list):
    print("\n" + "=" * 60)
    print("ARC SUMMARY")
    print("=" * 60)
    print(f"  {'Scenario':<35} {'Outcome':<10} {'Turns':<8} {'A score':<10} {'B score'}")
    print("  " + "-" * 58)

    for result in results:
        session = result.get("session", {})
        stats = result.get("agent_stats", {})
        name = session.get("scenario_id", "unknown")[:34]
        outcome = result.get("outcome", session.get("outcome", "?"))
        turns = session.get("turn_count", "?")
        a_score = _format_score(stats, "A")
        b_score = _format_score(stats, "B")
        print(f"  {name:<35} {outcome:<10} {str(turns):<8} {a_score:<10} {b_score}")
    print()


def _format_score(stats: dict, agent_id: str) -> str:
    if agent_id not in stats or stats[agent_id].get("avg_score") is None:
        return "-"
    return f"{float(stats[agent_id]['avg_score']):.2f}"


def run_arc_once(conn, args, run_number: int = 1) -> list:
    """Run one full arc and return stage summaries."""
    results = []
    run_id = str(uuid.uuid4()) if args.repeat > 1 else (args.run_id or str(uuid.uuid4()))
    run_label = args.run_label
    if args.repeat > 1 and run_label:
        run_label = f"{run_label}_{run_number:03d}"

    print(f"\nARC RUN ID: {run_id}")
    if run_label:
        print(f"ARC RUN LABEL: {run_label}")

    for index, scenario in enumerate(ARC, 1):
        print(f"\n{'=' * 60}")
        print(f"STAGE {index}/5 - {scenario['name'].upper()}")
        print(f"{'=' * 60}\n")

        result = run_scenario(
            conn,
            scenario,
            args.heartbeat,
            args.max_turns,
            run_id=run_id,
            run_label=run_label,
        )
        results.append(result)

        outcome = result.get("outcome", "unknown")
        print(f"\n  -> Stage {index} complete: {outcome}\n")

        if args.stop_on_fail and outcome != "win":
            print(f"  Stopping arc at Stage {index} (--stop-on-fail)\n")
            break

    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stop-on-fail",
        action="store_true",
        help="Stop arc if a scenario does not reach win state",
    )
    parser.add_argument(
        "--heartbeat",
        type=float,
        default=float(os.getenv("SDE_HEARTBEAT_SECONDS", "1")),
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=int(os.getenv("SDE_MAX_TURNS", "40")),
    )
    parser.add_argument("--preset-a", choices=sorted(PROVIDER_PRESETS), help="Provider/model preset for Agent A")
    parser.add_argument("--preset-b", choices=sorted(PROVIDER_PRESETS), help="Provider/model preset for Agent B")
    parser.add_argument("--run-id", help="Optional run grouping id for this arc")
    parser.add_argument("--run-label", help="Optional human run label, e.g. baseline or epoch_01")
    parser.add_argument("--repeat", type=int, default=1, help="Number of full arcs to run")
    args = parser.parse_args()

    if args.repeat < 1:
        raise SystemExit("--repeat must be at least 1")
    if args.repeat > 1 and args.run_id:
        raise SystemExit("--run-id cannot be used with --repeat because each arc needs a fresh run_id")

    if args.preset_a:
        apply_preset("A", args.preset_a)
    if args.preset_b:
        apply_preset("B", args.preset_b)

    conn = connect()
    all_results = []

    try:
        for run_number in range(1, args.repeat + 1):
            print(f"\n{'=' * 60}")
            print(f"ARC {run_number}/{args.repeat}")
            print(f"{'=' * 60}\n")
            all_results.extend(run_arc_once(conn, args, run_number=run_number))

    finally:
        print_arc_summary(all_results)
        conn.close()
