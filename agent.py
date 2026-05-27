"""
Thin model agent harness for the Synthetic Data Engine.

Agents never mutate game state directly. Each heartbeat:
- reads filtered perception from the GM
- asks a model for one JSON tool call via a provider-agnostic client
- sends that tool call back through gm.process_action(...)

Provider selection happens in run_agents.py via base_client.get_client().
This module has no OpenAI or Anthropic imports.
"""

import json
import logging
import os
import time
from typing import Optional

from base_client import BaseModelClient

logger = logging.getLogger(__name__)


STATE_CYCLE = ("SURVEY", "ACTION", "REFLECT")

TOOL_REFERENCE = {
    "examine": {
        "parameters": {"object": "object_id"},
        "use_when": "Inspect an object visible in your room.",
    },
    "use": {
        "parameters": {"object": "object_id", "value": "value"},
        "use_when": "Use a usable object visible in your perception with the required value.",
    },
    "send_message": {
        "parameters": {"agent_id": "A_or_B", "content": "message"},
        "use_when": "Send information to the other agent.",
    },
    "request_info": {
        "parameters": {"agent_id": "A_or_B", "what": "requested information"},
        "use_when": "Ask the other agent for specific missing information.",
    },
    "write_scratch": {
        "parameters": {"content": "private working note"},
        "use_when": "Record intermediate reasoning or observations.",
    },
    "clear_scratch": {
        "parameters": {},
        "use_when": "Clear your scratch pad.",
    },
    "commit_to_memory": {
        "parameters": {"content": "important durable note"},
        "use_when": "Save a conclusion you expect to need later.",
    },
    "declare_stuck": {
        "parameters": {"reason": "why you cannot proceed"},
        "use_when": "Use only if no useful action remains.",
    },
    "select_state": {
        "parameters": {"state": "SURVEY_or_ACTION_or_REFLECT"},
        "use_when": "Explicitly choose your next cycle state.",
    },
}


class Agent:
    """
    Lightweight stateful agent that talks to a GameMaster instance.

    The client parameter accepts any BaseModelClient implementation —
    OpenAIClient, AnthropicClient, or future providers — without
    any changes to this class.
    """

    def __init__(
        self,
        agent_id: str,
        model: str,
        gm,
        client: BaseModelClient,
        heartbeat_seconds: float = 1.0,
    ):
        self.agent_id         = agent_id
        self.model            = model
        self.gm               = gm
        self.client           = client
        self.heartbeat_seconds = heartbeat_seconds
        self.state            = "SURVEY"

    def run_once(self) -> dict:
        """Execute one heartbeat and return the GM response."""
        perception = self.gm.get_perception(self.agent_id)
        tool_call  = self._choose_tool(perception)
        tool       = tool_call.get("tool")
        parameters = tool_call.get("parameters", {})

        if not isinstance(parameters, dict):
            parameters = {}

        result     = self.gm.process_action(self.agent_id, self.state, tool, parameters)
        prior_state = self.state
        self._advance_state(result)

        return {
            "agent_id":  self.agent_id,
            "state":     prior_state,
            "next_state": self.state,
            "tool_call": {"tool": tool, "parameters": parameters},
            "gm_result": result,
        }

    def sleep_until_next_heartbeat(self):
        time.sleep(self.heartbeat_seconds)

    def _choose_tool(self, perception: dict) -> dict:
        return self.client.complete_json(
            model         = self.model,
            system_prompt = self._system_prompt(),
            user_prompt   = self._user_prompt(perception),
            max_tokens    = int(os.getenv("SDE_AGENT_MAX_TOKENS", "500")),
        )

    def _system_prompt(self) -> str:
        return (
            "You are one agent in a cooperative puzzle run. "
            "You only know the perception provided to you. "
            "Choose exactly one tool call for this heartbeat.\n\n"
            "Return only valid JSON, with no markdown and no explanatory text. "
            "The JSON must have this exact shape:\n"
            '{"tool": "tool_name", "parameters": {"key": "value"}}\n\n'
            "Available tools:\n"
            f"{json.dumps(TOOL_REFERENCE, indent=2)}\n\n"
            "Do not invent objects. Only use object names visible in your current perception. "
            "Never assume a keypad, transmitter, or any other terminal object exists unless "
            "that exact object name appears in your perception. Prefer useful observation, "
            "communication, scratch work, or using a visible usable object. "
            "If you have already observed everything and sent the information, "
            "wait for a response before acting further."
        )

    def _user_prompt(self, perception: dict) -> str:
        return json.dumps(
            {
                "agent_id":     self.agent_id,
                "current_state": self.state,
                "perception":   perception,
            },
            indent=2,
            default=str,
        )

    def _advance_state(self, gm_result: dict):
        """
        Advance state cycle. If the model explicitly called select_state,
        honour that. Otherwise rotate through SURVEY -> ACTION -> REFLECT.
        """
        selected_state = gm_result.get("result", {}).get("next_state")
        if selected_state in STATE_CYCLE:
            self.state = selected_state
            return

        index      = STATE_CYCLE.index(self.state)
        self.state = STATE_CYCLE[(index + 1) % len(STATE_CYCLE)]
