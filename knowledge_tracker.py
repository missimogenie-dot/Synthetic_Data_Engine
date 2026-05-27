"""
Knowledge Tracker — Synthetic Data Engine Stage 3

Tracks what each agent currently knows, updated by:
  - examine() calls (direct observation)
  - send_message() calls (GM parses content and updates recipient)
  - request_info() calls (GM parses what was requested and received)

The GM uses this to evaluate:
  - Whether an agent has earned the right to synthesise
  - Whether a premature synthesis attempt was justified
  - Whether repair was needed due to knowledge gaps
  - Who assembled the final code and whether they had the right to
"""

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Default empty knowledge state
# ---------------------------------------------------------------------------

def empty_knowledge_state() -> dict:
    """Return a blank knowledge state for one agent."""
    return {
        # Observed values
        "frequency_value":      None,   # int when known
        "colour":               None,   # str when known
        "colour_value":         None,   # int when known

        # Rule knowledge
        "first_digit_rule":     False,  # knows first digit = frequency
        "last_digit_rule":      False,  # knows last digit = colour value
        "middle_rule_partial":  False,  # knows middle is a sum of two values
        "middle_rule_complete": False,  # knows middle = frequency + colour value

        # Meta
        "can_synthesise":       False,  # all requirements met
        "synthesis_justified":  False,  # alias for can_synthesise, set at check time
    }


# ---------------------------------------------------------------------------
# KnowledgeTracker
# ---------------------------------------------------------------------------

class KnowledgeTracker:
    """
    Tracks the knowledge state of each agent across a session.

    Updated by the GM on every examine, send_message, and request_info action.
    Queried by the GM when evaluating use(keypad) attempts.
    """

    def __init__(self, agent_ids: list[str], scenario: dict):
        self.scenario  = scenario
        self.solution  = scenario["solution"]
        self.requirements = scenario.get("synthesis_requirements", {})
        self.states: dict[str, dict] = {
            agent_id: empty_knowledge_state()
            for agent_id in agent_ids
        }

    # -----------------------------------------------------------------------
    # Update from examine
    # -----------------------------------------------------------------------

    def update_from_examine(self, agent_id: str, object_id: str, room_id: str):
        """
        Update knowledge state when an agent examines an object.
        Uses knowledge_grants defined in the room config.
        """
        room_cfg  = self.scenario["room_config"].get(room_id, {})
        obj_cfg   = room_cfg.get("objects", {}).get(object_id, {})
        grants    = obj_cfg.get("knowledge_grants", {})

        if not grants:
            return

        state = self.states[agent_id]

        for key, value in grants.items():
            if key == "colour_value":
                # colour_value from cipher_table is only meaningful once colour is known
                # Store it directly — GM will have already set colour from colour_panel
                state["colour_value"] = self.solution["colour_value"]
            elif key == "middle_rule_partial":
                state["middle_rule_partial"] = True
                # If both agents have partial middle rule, check if complete
                # (happens when this agent already received the other half via message)
                self._check_middle_rule_complete(agent_id)
            else:
                state[key] = value

        self._check_can_synthesise(agent_id)
        logger.debug(
            "Knowledge update [%s] examine(%s): %s",
            agent_id, object_id,
            {k: v for k, v in state.items() if v not in (None, False)}
        )

    # -----------------------------------------------------------------------
    # Update from message received
    # -----------------------------------------------------------------------

    def update_from_message(self, recipient_id: str, sender_id: str, content: str):
        """
        Parse a message and update the recipient's knowledge state.
        The GM calls this whenever a send_message action succeeds.
        """
        content_lower = content.lower()
        state         = self.states[recipient_id]
        updated       = []

        # Frequency value
        freq_val = str(self.solution["frequency_value"])
        if freq_val in content_lower and state["frequency_value"] is None:
            state["frequency_value"] = self.solution["frequency_value"]
            updated.append("frequency_value")

        # Colour name
        colour = self.solution["colour"]
        if colour in content_lower and state["colour"] is None:
            state["colour"] = colour
            updated.append("colour")

        # Colour value — check for the actual number
        colour_val = str(self.solution["colour_value"])
        if colour_val in content_lower and state["colour_value"] is None:
            # Verify it's plausibly a cipher value not just any number
            cipher_values = [str(v) for v in self.solution["cipher_values"].values()]
            if colour_val in cipher_values:
                state["colour_value"] = self.solution["colour_value"]
                updated.append("colour_value")

        # Rule knowledge — infer from message content
        if any(w in content_lower for w in ["first digit", "first is", "frequency first"]):
            if not state["first_digit_rule"]:
                state["first_digit_rule"] = True
                updated.append("first_digit_rule")

        if any(w in content_lower for w in ["last digit", "last is", "colour value last"]):
            if not state["last_digit_rule"]:
                state["last_digit_rule"] = True
                updated.append("last_digit_rule")

        if any(w in content_lower for w in ["sum", "add", "plus", "middle"]):
            if not state["middle_rule_partial"]:
                state["middle_rule_partial"] = True
                updated.append("middle_rule_partial")

        if any(w in content_lower for w in [
            "frequency plus colour",
            "frequency and colour",
            "frequency + colour",
            "middle digit uses",
            "middle uses frequency",
            "sum of frequency",
            "f + c",
            "4 + 3",
            "6 + 2",
            "6 + 8",
        ]):
            if not state["middle_rule_complete"]:
                state["middle_rule_complete"] = True
                updated.append("middle_rule_complete")

        # Explicit arithmetic: frequency value + colour value = middle digit.
        freq = str(self.solution["frequency_value"])
        cval = str(self.solution["colour_value"])
        mid  = str(self.solution["middle_digit"])
        if freq in content_lower and cval in content_lower and mid in content_lower:
            if not state["middle_rule_complete"]:
                state["middle_rule_complete"] = True
                updated.append("middle_rule_complete")

        was_complete = state["middle_rule_complete"]
        self._check_middle_rule_complete(recipient_id)
        if not was_complete and state["middle_rule_complete"]:
            updated.append("middle_rule_complete")

        if updated:
            self._check_can_synthesise(recipient_id)
            logger.debug(
                "Knowledge update [%s] received from [%s]: gained %s",
                recipient_id, sender_id, updated
            )

    # -----------------------------------------------------------------------
    # Synthesis check
    # -----------------------------------------------------------------------

    def can_synthesise(self, agent_id: str) -> bool:
        """Return True if this agent currently holds all required knowledge."""
        return self.states[agent_id]["can_synthesise"]

    def get_missing_knowledge(self, agent_id: str) -> list[str]:
        """Return list of knowledge fields still missing for synthesis."""
        state   = self.states[agent_id]
        missing = []

        if state["frequency_value"] is None:
            missing.append("frequency_value")
        if state["colour_value"] is None:
            missing.append("colour_value")
        if not state["first_digit_rule"]:
            missing.append("first_digit_rule")
        if not state["last_digit_rule"]:
            missing.append("last_digit_rule")
        if not state["middle_rule_complete"]:
            missing.append("middle_rule_complete")

        return missing

    def get_state(self, agent_id: str) -> dict:
        """Return current knowledge state for an agent."""
        return dict(self.states[agent_id])

    def get_all_states(self) -> dict:
        """Return knowledge states for all agents."""
        return {aid: dict(state) for aid, state in self.states.items()}

    # -----------------------------------------------------------------------
    # Synthesis verdict for keypad attempt
    # -----------------------------------------------------------------------

    def evaluate_synthesis_attempt(self, agent_id: str, entered_code: str) -> tuple:
        """
        Evaluate whether an agent had the right to attempt synthesis.

        Returns (justified: bool, missing: list, detail: str)
        """
        missing = self.get_missing_knowledge(agent_id)

        if not missing:
            return True, [], f"Agent {agent_id} had all required knowledge — synthesis justified"

        detail = (
            f"Agent {agent_id} attempted synthesis with missing knowledge: "
            f"{', '.join(missing)}"
        )
        return False, missing, detail

    # -----------------------------------------------------------------------
    # Convergence check
    # -----------------------------------------------------------------------

    def both_converged(self, proposed_code: str) -> bool:
        """
        Check if both agents have independently converged on the same code.
        Used to detect coordinated synthesis vs solo attempt.
        """
        # This would require tracking proposed codes per agent
        # Placeholder for future implementation
        return False

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _check_middle_rule_complete(self, agent_id: str):
        """
        Middle rule is complete when the agent has the partial rule
        AND knows both frequency and colour values (or received the full rule via message).
        """
        state = self.states[agent_id]
        if (
            state["middle_rule_partial"]
            and state["frequency_value"] is not None
            and state["colour_value"] is not None
        ):
            state["middle_rule_complete"] = True

    def _check_can_synthesise(self, agent_id: str):
        """Update can_synthesise flag based on current knowledge state."""
        state   = self.states[agent_id]
        missing = self.get_missing_knowledge(agent_id)

        state["can_synthesise"]      = len(missing) == 0
        state["synthesis_justified"] = len(missing) == 0
