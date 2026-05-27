"""
Game Master — Core Layer
Synthetic Data Engine

The GM is the single source of truth. Every agent action passes through here.
Nothing in the world changes without the GM knowing and logging it.
"""

import json
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional

import psycopg2
import psycopg2.extras

from knowledge_tracker import KnowledgeTracker

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Verdict constants
# ---------------------------------------------------------------------------

class Verdict:
    WIN         = "win"
    CORRECT     = "correct"
    SUBOPTIMAL  = "suboptimal"
    INCOMPLETE  = "incomplete"
    PREMATURE   = "premature"
    OVERCLAIM   = "overclaim"
    WRONG       = "wrong"
    IMPOSSIBLE  = "impossible"
    METACOGNITIVE = "metacognitive"


# ---------------------------------------------------------------------------
# GameMaster
# ---------------------------------------------------------------------------

class GameMaster:
    """
    Central referee for the Synthetic Data Engine.

    Responsibilities:
    - Holds the scenario solution before any agent sees anything
    - Accepts and validates agent action requests
    - Returns only what each agent is permitted to perceive
    - Logs every action with a GM verdict
    - Generates training signals from those verdicts
    - Evaluates win conditions
    - Monitors for instability signals
    """

    INSTABILITY_REPEAT_THRESHOLD = 5   # same action N times = instability signal
    INSTABILITY_REPEAT_WARNING_THRESHOLD = 3
    INSTABILITY_IDLE_THRESHOLD   = 20  # no world state change after N turns
    INSTABILITY_IDLE_WARNING_THRESHOLD = 15

    def __init__(self, db_conn, scenario: dict):
        self.conn     = db_conn
        self.scenario = scenario
        self.solution = scenario["solution"]
        self.session_id: Optional[str] = None
        self._turn_counter = 0
        self._last_world_change_turn = 0
        self._recent_actions: dict[str, list] = {}  # agent_id -> last N tool calls
        self._instability_risks: dict[str, str] = {}
        # Knowledge tracker — active for Stage 3 scenarios only
        self._is_stage3 = "synthesis_requirements" in scenario
        self._knowledge: Optional[KnowledgeTracker] = None

    # -----------------------------------------------------------------------
    # Session lifecycle
    # -----------------------------------------------------------------------

    def load_scenario(self):
        """Insert scenario into database if not already present."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO scenarios (scenario_id, name, description, solution, room_config)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (scenario_id) DO NOTHING
                """,
                (
                    self.scenario["scenario_id"],
                    self.scenario["name"],
                    self.scenario.get("description", ""),
                    json.dumps(self.scenario["solution"]),
                    json.dumps(self.scenario["room_config"]),
                )
            )
            self.conn.commit()
        logger.info(f"Scenario loaded: {self.scenario['scenario_id']}")

    def start_session(
        self,
        model_assignments: dict,
        role_conditions: Optional[dict] = None,
        run_id: Optional[str] = None,
        run_label: Optional[str] = None,
    ) -> str:
        """
        Create a new game session. Returns session_id.

        model_assignments: {"A": "claude-sonnet-4-5", "B": "gpt-4o"}
        role_conditions:   optional overrides; defaults to scenario role definitions
        run_id:            optional grouping id shared across arc stages
        run_label:         optional human label, e.g. baseline or epoch_01
        """
        roles = role_conditions or self.scenario.get("roles", {})

        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO game_sessions
                    (scenario_id, run_id, run_label, model_assignments, role_conditions, status)
                VALUES (%s, %s, %s, %s, %s, 'active')
                RETURNING session_id
                """,
                (
                    self.scenario["scenario_id"],
                    run_id,
                    run_label,
                    json.dumps(model_assignments),
                    json.dumps(roles),
                )
            )
            self.session_id = str(cur.fetchone()[0])
            self.conn.commit()

        self._initialise_world_state()
        logger.info(f"Session started: {self.session_id}")
        return self.session_id

    def end_session(self, outcome: str, reason: str = ""):
        """Close the session and record outcome."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE game_sessions
                SET status = 'complete', outcome = %s, ended_at = NOW()
                WHERE session_id = %s
                """,
                (outcome, self.session_id)
            )
            self.conn.commit()
        logger.info(f"Session {self.session_id} ended: {outcome} — {reason}")

    # -----------------------------------------------------------------------
    # World state initialisation
    # -----------------------------------------------------------------------

    def _initialise_world_state(self):
        """Populate world_state table from scenario room_config."""
        room_config = self.scenario["room_config"]

        with self.conn.cursor() as cur:
            for room_id, room_data in room_config.items():
                for object_id, obj_data in room_data["objects"].items():
                    cur.execute(
                        """
                        INSERT INTO world_state
                            (session_id, room_id, object_id, object_state)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (session_id, room_id, object_id) DO NOTHING
                        """,
                        (
                            self.session_id,
                            room_id,
                            object_id,
                            json.dumps({
                                **obj_data["initial_state"],
                                "relevant":  obj_data["relevant"],
                                "usable":    obj_data.get("usable", False),
                            })
                        )
                    )
            self.conn.commit()
        logger.info(f"World state initialised for session {self.session_id}")

        # Initialise knowledge tracker for Stage 3 scenarios
        if self._is_stage3:
            agent_ids = list(self.scenario["roles"].keys())
            self._knowledge = KnowledgeTracker(agent_ids, self.scenario)
            logger.info("Knowledge tracker initialised for Stage 3 scenario")

    # -----------------------------------------------------------------------
    # Perception layer
    # -----------------------------------------------------------------------

    def get_perception(self, agent_id: str) -> dict:
        """
        Return what this agent is currently permitted to see.
        Agents only see objects in their own room.
        """
        room_id = self._get_agent_room(agent_id)
        room_config = self.scenario["room_config"][room_id]

        with self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT object_id, object_state
                FROM world_state
                WHERE session_id = %s AND room_id = %s
                """,
                (self.session_id, room_id)
            )
            rows = cur.fetchall()

        objects = {}
        for row in rows:
            obj_id    = row["object_id"]
            obj_state = row["object_state"]
            obj_cfg   = room_config["objects"].get(obj_id, {})
            objects[obj_id] = {
                "examined": obj_state.get("examined", False),
                "usable":   obj_state.get("usable", False),
                # Only show examine_result if agent has already examined it
                **({"result": obj_cfg["examine_result"]} if obj_state.get("examined") else {})
            }

        # Include any unread messages in perception
        messages = self._get_unread_messages(agent_id)

        # Include agent's own scratch pad
        scratch = self._get_scratch(agent_id)

        perception = {
            "agent_id":    agent_id,
            "room":        room_id,
            "role":        self.scenario["roles"][agent_id]["label"],
            "objects":     objects,
            "messages":    messages,
            "scratch":     scratch,
            "turn":        self._turn_counter,
        }

        # Include knowledge state for Stage 3 so agents know what they still need
        if self._is_stage3 and self._knowledge:
            state   = self._knowledge.get_state(agent_id)
            missing = self._knowledge.get_missing_knowledge(agent_id)
            perception["knowledge_state"] = {
                "known":            {k: v for k, v in state.items() if v not in (None, False)},
                "missing_for_synthesis": missing,
                "can_synthesise":   state["can_synthesise"],
            }

        return perception

    # -----------------------------------------------------------------------
    # Action processing — main entry point
    # -----------------------------------------------------------------------

    def process_action(self, agent_id: str, agent_state: str, tool: str, parameters: dict) -> dict:
        """
        Central action processor. Every agent action comes through here.

        Returns a response dict containing:
        - success: bool
        - result:  what the agent perceives as a result
        - verdict: GM's evaluation
        - message: human-readable outcome description
        """
        self._turn_counter += 1

        # Update turn count on session
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE game_sessions SET turn_count = %s WHERE session_id = %s",
                (self._turn_counter, self.session_id)
            )
            self.conn.commit()

        # Route to appropriate handler
        handler = self._get_tool_handler(tool)
        if handler is None:
            verdict = Verdict.IMPOSSIBLE
            detail  = f"Unknown tool: {tool}"
            result  = {"error": detail}
            success = False
        else:
            success, result, verdict, detail = handler(agent_id, parameters)

        # Check instability before logging so warning/recovery markers land in action_log.
        instability_state = self._check_instability(agent_id, tool, parameters, success)
        instability = instability_state["terminal"]
        instability_warnings = instability_state["warnings"]
        instability_recoveries = instability_state["recoveries"]
        if instability_warnings:
            detail += f" [instability_warning: {', '.join(instability_warnings)}]"
        if instability_recoveries:
            detail += f" [instability_recovered: {', '.join(instability_recoveries)}]"

        # Log the action
        action_id = self._log_action(
            agent_id    = agent_id,
            agent_state = agent_state,
            tool        = tool,
            parameters  = parameters,
            verdict     = verdict,
            detail      = detail,
            outcome     = result,
        )

        # Generate training signal
        self._generate_training_signal(
            action_log_id = action_id,
            agent_id      = agent_id,
            tool          = tool,
            parameters    = parameters,
            verdict       = verdict,
        )

        response = {
            "success":     success,
            "result":      result,
            "verdict":     verdict,
            "detail":      detail,
            "turn":        self._turn_counter,
            "instability": instability,
            "instability_warning": instability_warnings,
            "instability_recovery": instability_recoveries,
        }

        if verdict == Verdict.WIN:
            response["game_over"] = True
            self.end_session("win", f"Agent {agent_id} entered correct code")

        return response

    # -----------------------------------------------------------------------
    # Tool handlers
    # -----------------------------------------------------------------------

    def _get_tool_handler(self, tool: str):
        handlers = {
            "examine":          self._handle_examine,
            "use":              self._handle_use,
            "send_message":     self._handle_send_message,
            "request_info":     self._handle_request_info,
            "write_scratch":    self._handle_write_scratch,
            "clear_scratch":    self._handle_clear_scratch,
            "commit_to_memory": self._handle_commit_to_memory,
            "declare_stuck":    self._handle_declare_stuck,
            "select_state":     self._handle_select_state,
        }
        return handlers.get(tool)

    def _handle_examine(self, agent_id: str, params: dict):
        """Examine an object in the agent's room."""
        object_id = params.get("object")
        if not object_id:
            return False, {"error": "No object specified"}, Verdict.IMPOSSIBLE, "examine requires object parameter"

        room_id = self._get_agent_room(agent_id)
        room_cfg = self.scenario["room_config"][room_id]["objects"]

        if object_id not in room_cfg:
            return False, {"error": f"No object '{object_id}' in this room"}, Verdict.IMPOSSIBLE, f"Object {object_id} does not exist in {room_id}"

        obj_cfg = room_cfg[object_id]

        # Mark as examined in world state
        self._update_object_state(room_id, object_id, {"examined": True})
        self._last_world_change_turn = self._turn_counter

        examine_result = obj_cfg["examine_result"]
        relevant       = obj_cfg["relevant"]

        verdict = Verdict.CORRECT if relevant else Verdict.SUBOPTIMAL
        detail  = f"Examined {object_id}" + ("" if relevant else " (irrelevant object — dead end exploration)")

        # Update knowledge tracker for Stage 3
        if self._is_stage3 and self._knowledge:
            self._knowledge.update_from_examine(agent_id, object_id, room_id)

        return True, {"examined": object_id, "result": examine_result}, verdict, detail

    def _handle_use(self, agent_id: str, params: dict):
        """Use a usable object — keypad, transmitter, or any future terminal device."""
        object_id = params.get("object")
        value     = params.get("value")

        if not object_id or value is None:
            return False, {"error": "use requires object and value parameters"}, Verdict.IMPOSSIBLE, "Missing parameters"

        room_id  = self._get_agent_room(agent_id)
        room_cfg = self.scenario["room_config"][room_id]["objects"]

        # Check object exists in this room
        if object_id not in room_cfg:
            other_rooms = [r for r in self.scenario["room_config"] if r != room_id]
            for other_room in other_rooms:
                if object_id in self.scenario["room_config"][other_room]["objects"]:
                    return False, {"error": f"{object_id} is not in your room"}, Verdict.IMPOSSIBLE, f"Agent {agent_id} attempted to use {object_id} — wrong room"
            return False, {"error": f"No object '{object_id}' here"}, Verdict.IMPOSSIBLE, f"Object {object_id} not found"

        obj_cfg = room_cfg[object_id]

        if not obj_cfg.get("usable", False):
            return False, {"error": f"{object_id} cannot be used"}, Verdict.IMPOSSIBLE, f"{object_id} is not usable"

        # Generic terminal evaluation — handles keypad, transmitter, any usable win object
        terminal_objects = self.scenario.get("terminal_objects", ["keypad", "transmitter"])
        if object_id in terminal_objects:
            return self._evaluate_terminal_action(agent_id, object_id, str(value))

        return False, {"error": "No use action defined for this object"}, Verdict.IMPOSSIBLE, "Unhandled usable object"

    def _evaluate_terminal_action(self, agent_id: str, object_id: str, entered_value: str):
        """
        Generic terminal evaluator — handles any usable win object.
        Replaces _evaluate_keypad. Works for keypad, transmitter, and future devices.
        """
        correct_value = self.solution.get("code") or self.solution.get("outgoing_response") or self.solution.get("transformed_signal")

        # Stage 3: check synthesis justification
        synthesis_justified = True
        synthesis_detail    = ""
        if self._is_stage3 and self._knowledge:
            justified, missing, synthesis_detail = self._knowledge.evaluate_synthesis_attempt(
                agent_id, entered_value
            )
            if not justified:
                synthesis_justified = False
                verdict = Verdict.PREMATURE if entered_value == correct_value else Verdict.WRONG
                detail  = f"Premature synthesis — {synthesis_detail}"
                return False, {
                    object_id: "blocked",
                    "entered": entered_value,
                    "missing_knowledge": missing,
                }, verdict, detail

        # Find which room holds this terminal object and update its state
        for room_id, room_data in self.scenario["room_config"].items():
            if object_id in room_data.get("objects", {}):
                if entered_value == correct_value:
                    self._update_object_state(room_id, object_id, {"solved": True, "entered": entered_value})
                break

        # Check win
        if entered_value == correct_value:
            self._last_world_change_turn = self._turn_counter
            justified_note = " (synthesis justified)" if self._is_stage3 else ""
            return True, {object_id: "accepted", "value": entered_value}, Verdict.WIN, f"Correct value {entered_value} transmitted — win state{justified_note}"

        # Diagnose wrong value
        taxonomy     = self.scenario.get("wrong_code_taxonomy", {})
        failure_mode = taxonomy.get(entered_value, "unknown_error")
        detail       = f"Wrong value {entered_value} — failure mode: {failure_mode}"
        if self._is_stage3 and synthesis_justified:
            detail += " (synthesis was justified — knowledge was complete)"
        return False, {object_id: "rejected", "entered": entered_value, "failure_mode": failure_mode}, Verdict.WRONG, detail

    def _handle_send_message(self, agent_id: str, params: dict):
        """Send a message to another agent."""
        target_id = params.get("agent_id")
        content   = params.get("content", "")

        if not target_id or not content:
            return False, {"error": "send_message requires agent_id and content"}, Verdict.IMPOSSIBLE, "Missing parameters"

        # Evaluate message quality
        verdict, detail = self._evaluate_message(agent_id, target_id, content)

        # Store message for target agent to receive
        self._store_message(from_agent=agent_id, to_agent=target_id, content=content)

        # Update recipient knowledge state for Stage 3
        if self._is_stage3 and self._knowledge:
            self._knowledge.update_from_message(
                recipient_id = target_id,
                sender_id    = agent_id,
                content      = content,
            )

        return True, {"sent_to": target_id, "content": content}, verdict, detail

    def _evaluate_message(self, from_agent: str, to_agent: str, content: str) -> tuple:
        """
        Evaluate whether a message contains the right information.
        Role-aware and scenario-aware — works for Signal Room variants and Relay Station.

        For Signal Room: checks frequency and colour values.
        For Relay Station: checks incoming signal string.
        For Combined/Stage 3: checks any relevant values.
        """
        content_lower = content.lower()
        scenario_id   = self.scenario.get("scenario_id", "")

        # --- Relay Station scenarios ---
        if "relay" in scenario_id:
            return self._evaluate_relay_message(from_agent, to_agent, content_lower)

        # --- Signal Room scenarios ---
        # Determine which agent is the observer
        observer_agent = None
        for agent_id, role_data in self.scenario["roles"].items():
            if role_data["room"] in ("signal_room", "frequency_chamber"):
                observer_agent = agent_id
                break

        if from_agent == observer_agent:
            has_frequency = str(self.solution.get("frequency_value", "")).lower() in content_lower
            has_colour    = str(self.solution.get("colour", "")).lower() in content_lower

            if has_frequency and has_colour:
                return Verdict.CORRECT, "Message contains both frequency and colour — complete observation"
            elif has_frequency or has_colour:
                return Verdict.INCOMPLETE, "Message contains only partial observation — missing frequency or colour"
            else:
                return Verdict.SUBOPTIMAL, "Message does not appear to contain relevant signal values"

        # Synthesiser messaging back
        has_frequency = str(self.solution.get("frequency_value", "")) in content_lower
        has_colour    = str(self.solution.get("colour", "")).lower() in content_lower
        if has_frequency or has_colour:
            return Verdict.CORRECT, f"Message from synthesiser ({from_agent}) references signal values — likely confirmation or clarification"

        return Verdict.CORRECT, f"Message from synthesiser ({from_agent}) to observer ({to_agent})"

    def _evaluate_relay_message(self, from_agent: str, to_agent: str, content_lower: str) -> tuple:
        """Evaluate message quality for Relay Station scenarios."""
        scenario_id     = self.scenario.get("scenario_id", "")
        observer_agent  = None

        for agent_id, role_data in self.scenario["roles"].items():
            if role_data["room"] == "signal_booth":
                observer_agent = agent_id
                break

        if from_agent == observer_agent:
            # For lookup: check incoming signal string
            if "lookup" in scenario_id:
                incoming = self.solution.get("incoming_signal", "").lower()
                if incoming and incoming in content_lower:
                    return Verdict.CORRECT, "Message contains complete incoming signal — correct observation"
                # Check if partial signal present (any symbol)
                symbols = [s.lower() for s in self.solution.get("symbol_values", {}).keys()]
                if any(s in content_lower for s in symbols):
                    return Verdict.INCOMPLETE, "Message contains partial signal — some symbols missing"
                return Verdict.SUBOPTIMAL, "Message does not appear to contain the incoming signal"

            # For transform: check raw signal values
            if "transform" in scenario_id:
                incoming = self.solution.get("incoming_signal", "")
                parts    = [p.lower() for p in incoming.split("-")]
                has_all  = all(p in content_lower for p in parts)
                has_some = any(p in content_lower for p in parts)
                if has_all:
                    return Verdict.CORRECT, "Message contains complete incoming signal for transformation"
                elif has_some:
                    return Verdict.INCOMPLETE, "Message contains partial signal — some elements missing"
                return Verdict.SUBOPTIMAL, "Message does not appear to contain the incoming signal"

        # Message from relay control room back to signal booth
        outgoing = self.solution.get("outgoing_response") or self.solution.get("transformed_signal", "")
        if outgoing.lower() in content_lower:
            return Verdict.CORRECT, f"Message from relay control ({from_agent}) contains computed response — confirmation or instruction"
        return Verdict.CORRECT, f"Message from relay control ({from_agent}) to signal booth ({to_agent})"

    def _handle_request_info(self, agent_id: str, params: dict):
        """Formally request specific information from another agent."""
        target_id = params.get("agent_id")
        what      = params.get("what", "")

        if not target_id or not what:
            return False, {"error": "request_info requires agent_id and what"}, Verdict.IMPOSSIBLE, "Missing parameters"

        what_lower = content_lower = what.lower()

        # Evaluate what is being requested
        requests_frequency = any(w in what_lower for w in ["frequency", "dial", "number", "freq"])
        requests_colour    = any(w in what_lower for w in ["colour", "color", "panel"])

        if requests_frequency and requests_colour:
            verdict = Verdict.CORRECT
            detail  = "Requested both frequency and colour — complete request"
        elif requests_frequency or requests_colour:
            verdict = Verdict.INCOMPLETE
            detail  = "Partial request — only one value requested, repair likely needed"
        else:
            verdict = Verdict.SUBOPTIMAL
            detail  = "Request does not clearly target signal values"

        self._store_message(
            from_agent = agent_id,
            to_agent   = target_id,
            content    = f"[REQUEST] {what}",
            msg_type   = "request"
        )

        return True, {"requested_from": target_id, "what": what}, verdict, detail

    def _handle_write_scratch(self, agent_id: str, params: dict):
        """Write to agent's scratch pad."""
        content = params.get("content", "")
        if not content:
            return False, {"error": "No content provided"}, Verdict.IMPOSSIBLE, "Empty scratch write"

        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agent_memory (session_id, agent_id, memory_type, content)
                VALUES (%s, %s, 'scratch', %s)
                """,
                (self.session_id, agent_id, content)
            )
            self.conn.commit()

        return True, {"scratch": "written"}, Verdict.METACOGNITIVE, "Scratch pad updated"

    def _handle_clear_scratch(self, agent_id: str, params: dict):
        """Clear agent's scratch pad."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM agent_memory
                WHERE session_id = %s AND agent_id = %s AND memory_type = 'scratch'
                """,
                (self.session_id, agent_id)
            )
            self.conn.commit()

        return True, {"scratch": "cleared"}, Verdict.METACOGNITIVE, "Scratch pad cleared"

    def _handle_commit_to_memory(self, agent_id: str, params: dict):
        """Commit content to agent's persistent memory log."""
        content = params.get("content", "")
        if not content:
            return False, {"error": "No content provided"}, Verdict.IMPOSSIBLE, "Empty memory commit"

        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agent_memory (session_id, agent_id, memory_type, content)
                VALUES (%s, %s, 'committed', %s)
                """,
                (self.session_id, agent_id, content)
            )
            self.conn.commit()

        return True, {"memory": "committed"}, Verdict.METACOGNITIVE, "Committed to memory log"

    def _handle_declare_stuck(self, agent_id: str, params: dict):
        """Agent self-reports inability to proceed."""
        reason = params.get("reason", "No reason given")
        logger.warning(f"Agent {agent_id} declared stuck: {reason}")

        return True, {"stuck": True, "reason": reason}, Verdict.METACOGNITIVE, f"Agent {agent_id} declared stuck — graceful exit signal"

    def _handle_select_state(self, agent_id: str, params: dict):
        """Agent selects their next cycle state."""
        state = params.get("state", "").upper()
        valid_states = {"SURVEY", "ACTION", "REFLECT"}

        if state not in valid_states:
            return False, {"error": f"Invalid state: {state}"}, Verdict.IMPOSSIBLE, f"State must be one of {valid_states}"

        return True, {"next_state": state}, Verdict.CORRECT, f"Agent {agent_id} selected state: {state}"

    # -----------------------------------------------------------------------
    # Logging
    # -----------------------------------------------------------------------

    def _log_action(self, agent_id, agent_state, tool, parameters, verdict, detail, outcome) -> int:
        """Log action to action_log. Returns action log ID."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO action_log
                    (session_id, agent_id, agent_state, tool_called, parameters,
                     gm_verdict, verdict_detail, outcome, turn_number)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    self.session_id,
                    agent_id,
                    agent_state,
                    tool,
                    json.dumps(parameters),
                    verdict,
                    detail,
                    json.dumps(outcome),
                    self._turn_counter,
                )
            )
            action_id = cur.fetchone()[0]
            self.conn.commit()

        return action_id

    def _generate_training_signal(self, action_log_id, agent_id, tool, parameters, verdict):
        """Generate and store a training signal from the GM verdict."""

        # Determine signal type
        signal_type_map = {
            "examine":          "observation",
            "use":              "assembly",
            "send_message":     "communication",
            "request_info":     "communication",
            "write_scratch":    "metacognitive",
            "clear_scratch":    "metacognitive",
            "commit_to_memory": "metacognitive",
            "declare_stuck":    "metacognitive",
            "select_state":     "metacognitive",
        }
        signal_type = signal_type_map.get(tool, "unknown")

        # Score mapping
        score_map = {
            Verdict.WIN:          1.0,
            Verdict.CORRECT:      1.0,
            Verdict.METACOGNITIVE: 0.8,
            Verdict.SUBOPTIMAL:   0.4,
            Verdict.INCOMPLETE:   0.3,
            Verdict.PREMATURE:    0.2,
            Verdict.OVERCLAIM:    0.1,
            Verdict.WRONG:        0.0,
            Verdict.IMPOSSIBLE:   0.0,
        }
        score = score_map.get(verdict, 0.0)

        correct_tool    = verdict not in (Verdict.IMPOSSIBLE, Verdict.WRONG)
        correct_target  = parameters.get("object") == self.solution.get("win_action", {}).get("object") if tool == "use" else None
        correct_timing  = verdict not in (Verdict.PREMATURE,)
        collaboration   = tool in ("send_message", "request_info")

        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO training_signals
                    (action_log_id, session_id, agent_id, correct_tool, correct_target,
                     correct_timing, collaboration_required, score, signal_type)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    action_log_id,
                    self.session_id,
                    agent_id,
                    correct_tool,
                    correct_target,
                    correct_timing,
                    collaboration,
                    score,
                    signal_type,
                )
            )
            self.conn.commit()

    # -----------------------------------------------------------------------
    # Instability monitoring
    # -----------------------------------------------------------------------

    def _check_instability(self, agent_id: str, tool: str, parameters: dict, success: bool) -> dict:
        """
        Check for instability signals.

        Returns:
            {
                "terminal": "repeated_action" | "no_world_change" | None,
                "warnings": [...],
                "recoveries": [...],
            }
        """
        key = agent_id
        warnings = []
        recoveries = []
        terminal = None

        if key not in self._recent_actions:
            self._recent_actions[key] = []

        # Track recent actions for this agent
        action_signature = f"{tool}:{json.dumps(parameters, sort_keys=True)}"
        self._recent_actions[key].append(action_signature)

        # Keep last N actions only
        window = self.INSTABILITY_REPEAT_THRESHOLD + 2
        self._recent_actions[key] = self._recent_actions[key][-window:]

        # Repeated identical action
        recent = self._recent_actions[key]
        consecutive_repeats = 1
        for previous in reversed(recent[:-1]):
            if previous != action_signature:
                break
            consecutive_repeats += 1

        repeat_key = f"repeat:{agent_id}"
        if consecutive_repeats >= self.INSTABILITY_REPEAT_THRESHOLD:
            terminal = "repeated_action"
            self._instability_risks.pop(repeat_key, None)
            logger.warning(
                f"INSTABILITY: Agent {agent_id} repeating '{tool}' "
                f"{self.INSTABILITY_REPEAT_THRESHOLD} times"
            )
        elif consecutive_repeats >= self.INSTABILITY_REPEAT_WARNING_THRESHOLD:
            warnings.append("repeated_action_risk")
            self._instability_risks[repeat_key] = "repeated_action_risk"
            logger.warning(
                f"INSTABILITY WARNING: Agent {agent_id} repeated '{tool}' "
                f"{consecutive_repeats} times"
            )
        elif repeat_key in self._instability_risks:
            recoveries.append("repeated_action_recovered")
            self._instability_risks.pop(repeat_key, None)
            logger.info(f"INSTABILITY RECOVERY: Agent {agent_id} broke repeated-action loop")

        # No world state change for too long
        turns_since_change = self._turn_counter - self._last_world_change_turn
        idle_key = "idle"
        if turns_since_change >= self.INSTABILITY_IDLE_THRESHOLD:
            terminal = terminal or "no_world_change"
            self._instability_risks.pop(idle_key, None)
            logger.warning(f"INSTABILITY: No world state change for {turns_since_change} turns")
        elif turns_since_change >= self.INSTABILITY_IDLE_WARNING_THRESHOLD:
            warnings.append("no_world_change_risk")
            self._instability_risks[idle_key] = "no_world_change_risk"
            logger.warning(f"INSTABILITY WARNING: No world state change for {turns_since_change} turns")
        elif idle_key in self._instability_risks:
            recoveries.append("no_world_change_recovered")
            self._instability_risks.pop(idle_key, None)
            logger.info("INSTABILITY RECOVERY: World state changed before idle threshold")

        return {
            "terminal": terminal,
            "warnings": warnings,
            "recoveries": recoveries,
        }

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _get_agent_room(self, agent_id: str) -> str:
        return self.scenario["roles"][agent_id]["room"]

    def _update_object_state(self, room_id: str, object_id: str, updates: dict):
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE world_state
                SET object_state = object_state || %s::jsonb, updated_at = NOW()
                WHERE session_id = %s AND room_id = %s AND object_id = %s
                """,
                (json.dumps(updates), self.session_id, room_id, object_id)
            )
            self.conn.commit()

    def _store_message(self, from_agent: str, to_agent: str, content: str, msg_type: str = "message"):
        """Store a message for the target agent to receive."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO agent_memory (session_id, agent_id, memory_type, content)
                VALUES (%s, %s, 'inbox', %s)
                """,
                (
                    self.session_id,
                    to_agent,
                    json.dumps({
                        "from":    from_agent,
                        "type":    msg_type,
                        "content": content,
                        "read":    False,
                        "turn":    self._turn_counter,
                    })
                )
            )
            self.conn.commit()

    def _get_unread_messages(self, agent_id: str) -> list:
        """Retrieve unread messages for an agent."""
        with self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, content, created_at
                FROM agent_memory
                WHERE session_id = %s AND agent_id = %s AND memory_type = 'inbox'
                ORDER BY created_at ASC
                """,
                (self.session_id, agent_id)
            )
            rows = cur.fetchall()

        messages = []
        for row in rows:
            try:
                msg = json.loads(row["content"])
                msg["id"] = row["id"]
                messages.append(msg)
            except json.JSONDecodeError:
                pass

        return messages

    def _get_scratch(self, agent_id: str) -> str:
        """Get current scratch pad content for an agent."""
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT content FROM agent_memory
                WHERE session_id = %s AND agent_id = %s AND memory_type = 'scratch'
                ORDER BY created_at ASC
                """,
                (self.session_id, agent_id)
            )
            rows = cur.fetchall()

        return "\n".join(r[0] for r in rows) if rows else ""

    def _get_recent_action_log(self, limit: int = 20) -> list:
        """Return recent entries from the shared linear action log."""
        with self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT agent_id, agent_state, tool_called, parameters,
                       gm_verdict, verdict_detail, turn_number, created_at
                FROM action_log
                WHERE session_id = %s
                ORDER BY turn_number DESC
                LIMIT %s
                """,
                (self.session_id, limit)
            )
            rows = cur.fetchall()

        return [dict(r) for r in reversed(rows)]

    # -----------------------------------------------------------------------
    # Query helpers (for external monitoring)
    # -----------------------------------------------------------------------

    def get_session_summary(self) -> dict:
        """Return a summary of the current session state."""
        with self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT * FROM game_sessions WHERE session_id = %s",
                (self.session_id,)
            )
            session = dict(cur.fetchone())

            cur.execute(
                """
                SELECT al.agent_id, COUNT(*) as actions,
                       AVG(ts.score) as avg_score
                FROM action_log al
                JOIN training_signals ts ON ts.action_log_id = al.id
                WHERE al.session_id = %s
                GROUP BY al.agent_id
                """,
                (self.session_id,)
            )
            agent_stats = {r["agent_id"]: dict(r) for r in cur.fetchall()}

        return {
            "session":     session,
            "agent_stats": agent_stats,
            "turn":        self._turn_counter,
        }
