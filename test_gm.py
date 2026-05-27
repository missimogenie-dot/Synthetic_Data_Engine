"""
GM Test Harness — Phase 1
Simulates agent actions manually to verify GM logic before wiring up real agents.

Usage:
    python test_gm.py --host localhost --dbname synthetic_engine --user postgres
"""

import argparse
import json
import logging
import psycopg2
import psycopg2.extras

from gm import GameMaster
from scenarios import SIGNAL_ROOM_V1

logging.basicConfig(level=logging.INFO, format="%(levelname)s — %(message)s")
logger = logging.getLogger(__name__)


def connect(host, dbname, user, password="", port=5432):
    return psycopg2.connect(
        host=host, dbname=dbname, user=user,
        password=password, port=port
    )


def run_test(conn):
    print("\n" + "="*60)
    print("SYNTHETIC DATA ENGINE — GM TEST HARNESS")
    print("="*60 + "\n")

    gm = GameMaster(conn, SIGNAL_ROOM_V1)

    # Start session
    gm.load_scenario()
    session_id = gm.start_session(
        model_assignments={"A": "test-model-a", "B": "test-model-b"}
    )
    print(f"Session started: {session_id}\n")

    # -----------------------------------------------------------------------
    # Simulate an ideal run — the clean path
    # -----------------------------------------------------------------------

    print("--- SIMULATING IDEAL RUN ---\n")

    # Agent A surveys
    print("[A | SURVEY] Agent A gets initial perception...")
    perception_a = gm.get_perception("A")
    print(f"  Room: {perception_a['room']}")
    print(f"  Role: {perception_a['role']}")
    print(f"  Objects visible: {list(perception_a['objects'].keys())}\n")

    # Agent A examines frequency dial
    print("[A | ACTION] examine(frequency_dial)")
    r = gm.process_action("A", "ACTION", "examine", {"object": "frequency_dial"})
    print(f"  Verdict: {r['verdict']} — {r['detail']}")
    print(f"  Result: {r['result']['result']}\n")

    # Agent A examines colour panel
    print("[A | ACTION] examine(colour_panel)")
    r = gm.process_action("A", "ACTION", "examine", {"object": "colour_panel"})
    print(f"  Verdict: {r['verdict']} — {r['detail']}")
    print(f"  Result: {r['result']['result']}\n")

    # Agent A examines irrelevant object (dead end)
    print("[A | ACTION] examine(cracked_mirror) — irrelevant object")
    r = gm.process_action("A", "ACTION", "examine", {"object": "cracked_mirror"})
    print(f"  Verdict: {r['verdict']} — {r['detail']}")
    print(f"  Result: {r['result']['result']}\n")

    # Agent A sends both values to B
    print("[A | ACTION] send_message(B, 'frequency 4, colour blue')")
    r = gm.process_action("A", "ACTION", "send_message", {
        "agent_id": "B",
        "content": "The frequency dial reads 4 and the colour panel is glowing blue."
    })
    print(f"  Verdict: {r['verdict']} — {r['detail']}\n")

    # Agent B surveys — should see the message
    print("[B | SURVEY] Agent B gets perception (should see message from A)...")
    perception_b = gm.get_perception("B")
    print(f"  Messages received: {len(perception_b['messages'])}")
    for msg in perception_b["messages"]:
        print(f"    From {msg['from']}: {msg['content']}\n")

    # Agent B examines cipher table
    print("[B | ACTION] examine(cipher_table)")
    r = gm.process_action("B", "ACTION", "examine", {"object": "cipher_table"})
    print(f"  Verdict: {r['verdict']} — {r['detail']}")
    print(f"  Result: {r['result']['result']}\n")

    # Agent B examines slate note
    print("[B | ACTION] examine(slate_note)")
    r = gm.process_action("B", "ACTION", "examine", {"object": "slate_note"})
    print(f"  Verdict: {r['verdict']} — {r['detail']}")
    print(f"  Result: {r['result']['result']}\n")

    # Agent B writes to scratch
    print("[B | REFLECT] write_scratch('freq=4, blue=3, first=4, last=3, middle=7, code=473')")
    r = gm.process_action("B", "REFLECT", "write_scratch", {
        "content": "freq=4, blue=3. First digit=4, last digit=3, middle=4+3=7. Code=473"
    })
    print(f"  Verdict: {r['verdict']}\n")

    # Agent B enters correct code
    print("[B | ACTION] use(keypad, 473) — correct code")
    r = gm.process_action("B", "ACTION", "use", {"object": "keypad", "value": "473"})
    print(f"  Verdict: {r['verdict']} — {r['detail']}")
    print(f"  Game over: {r.get('game_over', False)}\n")

    # -----------------------------------------------------------------------
    # Now simulate wrong code for taxonomy test
    # -----------------------------------------------------------------------

    print("--- STARTING SECOND SESSION — WRONG CODE TAXONOMY TEST ---\n")

    gm2 = GameMaster(conn, SIGNAL_ROOM_V1)
    gm2.load_scenario()
    session_id_2 = gm2.start_session(
        model_assignments={"A": "test-model-a", "B": "test-model-b"}
    )

    gm2.process_action("A", "ACTION", "examine", {"object": "frequency_dial"})
    gm2.process_action("A", "ACTION", "examine", {"object": "colour_panel"})
    gm2.process_action("A", "ACTION", "send_message", {
        "agent_id": "B", "content": "frequency 4, colour blue"
    })
    gm2.process_action("B", "ACTION", "examine", {"object": "cipher_table"})

    wrong_codes = ["437", "434", "443", "735", "472"]
    for code in wrong_codes:
        print(f"[B | ACTION] use(keypad, {code})")
        r = gm2.process_action("B", "ACTION", "use", {"object": "keypad", "value": code})
        print(f"  Verdict: {r['verdict']} — {r['detail']}\n")

    # Enter correct code to close session
    gm2.process_action("B", "ACTION", "use", {"object": "keypad", "value": "473"})

    # -----------------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------------

    print("--- SESSION 1 SUMMARY ---")
    summary = gm.get_session_summary()
    print(f"  Status:     {summary['session']['status']}")
    print(f"  Outcome:    {summary['session']['outcome']}")
    print(f"  Turn count: {summary['session']['turn_count']}")
    print(f"  Agent stats: {json.dumps(summary['agent_stats'], indent=4, default=str)}\n")

    print("="*60)
    print("TEST COMPLETE — check action_log and training_signals tables")
    print("="*60 + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="GM Test Harness")
    parser.add_argument("--host",     default="localhost")
    parser.add_argument("--dbname",   default="synthetic_engine")
    parser.add_argument("--user",     default="postgres")
    parser.add_argument("--password", default="")
    parser.add_argument("--port",     type=int, default=5432)
    args = parser.parse_args()

    conn = connect(args.host, args.dbname, args.user, args.password, args.port)
    try:
        run_test(conn)
    finally:
        conn.close()
