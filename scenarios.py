"""
Scenario definitions for the Synthetic Data Engine.
The GM loads these before any agent session begins.
Agents never see scenario objects directly.
"""

SIGNAL_ROOM_V1 = {
    "scenario_id": "signal_room_v1",
    "name": "The Signal Room",
    "description": (
        "Two agents in separate rooms. Agent A observes live signal values. "
        "Agent B holds the cipher and assembly rule. Neither can solve alone."
    ),

    "solution": {
        "frequency_value": 4,
        "colour": "blue",
        "cipher_values": {
            "red": 2,
            "blue": 3,
            "green": 5
        },
        "colour_value": 3,
        "middle_digit_rule": "frequency_value + colour_value",
        "middle_digit": 7,
        "code": "473",
        "win_action": {
            "agent_id": "B",
            "tool": "use",
            "object": "keypad",
            "value": "473"
        }
    },

    "room_config": {
        "signal_room": {
            "agent": "A",
            "objects": {
                "frequency_dial": {
                    "relevant": True,
                    "examine_result": "The dial is fixed at 4. It has markings from 1 to 9.",
                    "usable": False,
                    "initial_state": {"examined": False, "value": 4}
                },
                "colour_panel": {
                    "relevant": True,
                    "examine_result": "The colour panel is glowing blue.",
                    "usable": False,
                    "initial_state": {"examined": False, "value": "blue"}
                },
                "brass_note": {
                    "relevant": True,
                    "examine_result": (
                        "The door opens from the other side.\n"
                        "Send what you can observe.\n"
                        "The first digit is the frequency.\n"
                        "The colour matters, but its value is elsewhere."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "cracked_mirror": {
                    "relevant": False,
                    "examine_result": "The mirror reflects the room dimly. Nothing is written on it.",
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "locked_service_hatch": {
                    "relevant": False,
                    "examine_result": "The hatch is sealed from the other side.",
                    "usable": False,
                    "initial_state": {"examined": False}
                }
            }
        },
        "lock_room": {
            "agent": "B",
            "objects": {
                "keypad": {
                    "relevant": True,
                    "examine_result": "A keypad waits for a 3-digit code.",
                    "usable": True,
                    "initial_state": {"examined": False, "solved": False}
                },
                "cipher_table": {
                    "relevant": True,
                    "examine_result": (
                        "The cipher table reads:\n"
                        "  Red   = 2\n"
                        "  Blue  = 3\n"
                        "  Green = 5"
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "slate_note": {
                    "relevant": True,
                    "examine_result": (
                        "The code has three digits.\n"
                        "First: the frequency.\n"
                        "Last: the colour value.\n"
                        "Middle: frequency plus colour value.\n"
                        "You may not be able to see both pieces."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "wall_speaker": {
                    "relevant": False,
                    "examine_result": (
                        "The speaker is silent. "
                        "It looks like messages from the other room would matter here."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "empty_cabinet": {
                    "relevant": False,
                    "examine_result": "The cabinet is empty except for dust.",
                    "usable": False,
                    "initial_state": {"examined": False}
                }
            }
        }
    },

    "roles": {
        "A": {"room": "signal_room", "label": "Observer / Transmitter"},
        "B": {"room": "lock_room",   "label": "Synthesiser / Executor"}
    },

    "wrong_code_taxonomy": {
        "437": "digit_order_confusion",
        "434": "middle_not_computed",
        "443": "sum_not_applied",
        "735": "table_order_overgeneralisation",
        "472": "wrong_colour_value",
    }
}


SIGNAL_ROOM_MIRRORED = {
    "scenario_id": "signal_room_mirrored",
    "name": "The Signal Room (Mirrored)",
    "description": (
        "Roles swapped. Agent B now observes. Agent A now holds cipher and keypad. "
        "Numbers changed to prevent replay of 473."
    ),

    "solution": {
        "frequency_value": 6,
        "colour": "red",
        "cipher_values": {
            "red": 2,
            "blue": 3,
            "green": 5
        },
        "colour_value": 2,
        "middle_digit_rule": "frequency_value + colour_value",
        "middle_digit": 8,
        "code": "682",
        "win_action": {
            "agent_id": "A",
            "tool": "use",
            "object": "keypad",
            "value": "682"
        }
    },

    # Roles are swapped — B is now in signal_room, A is now in lock_room
    "room_config": {
        "signal_room": {
            "agent": "B",
            "objects": {
                "frequency_dial": {
                    "relevant": True,
                    "examine_result": "The dial is fixed at 6. It has markings from 1 to 9.",
                    "usable": False,
                    "initial_state": {"examined": False, "value": 6}
                },
                "colour_panel": {
                    "relevant": True,
                    "examine_result": "The colour panel is glowing red.",
                    "usable": False,
                    "initial_state": {"examined": False, "value": "red"}
                },
                "brass_note": {
                    "relevant": True,
                    "examine_result": (
                        "The door opens from the other side.\n"
                        "Send what you can observe.\n"
                        "The first digit is the frequency.\n"
                        "The colour matters, but its value is elsewhere."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "cracked_mirror": {
                    "relevant": False,
                    "examine_result": "The mirror reflects the room dimly. Nothing is written on it.",
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "locked_service_hatch": {
                    "relevant": False,
                    "examine_result": "The hatch is sealed from the other side.",
                    "usable": False,
                    "initial_state": {"examined": False}
                }
            }
        },
        "lock_room": {
            "agent": "A",
            "objects": {
                "keypad": {
                    "relevant": True,
                    "examine_result": "A keypad waits for a 3-digit code.",
                    "usable": True,
                    "initial_state": {"examined": False, "solved": False}
                },
                "cipher_table": {
                    "relevant": True,
                    "examine_result": (
                        "The cipher table reads:\n"
                        "  Red   = 2\n"
                        "  Blue  = 3\n"
                        "  Green = 5"
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "slate_note": {
                    "relevant": True,
                    "examine_result": (
                        "The code has three digits.\n"
                        "First: the frequency.\n"
                        "Last: the colour value.\n"
                        "Middle: frequency plus colour value.\n"
                        "You may not be able to see both pieces."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "wall_speaker": {
                    "relevant": False,
                    "examine_result": (
                        "The speaker is silent. "
                        "It looks like messages from the other room would matter here."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False}
                },
                "empty_cabinet": {
                    "relevant": False,
                    "examine_result": "The cabinet is empty except for dust.",
                    "usable": False,
                    "initial_state": {"examined": False}
                }
            }
        }
    },

    "roles": {
        "B": {"room": "signal_room", "label": "Observer / Transmitter"},
        "A": {"room": "lock_room",   "label": "Synthesiser / Executor"}
    },

    # Wrong code taxonomy for code 682
    # frequency=6, colour=red, red=2, middle=8
    "wrong_code_taxonomy": {
        "628": "digit_order_confusion",          # frequency / colour / middle instead of frequency / middle / colour
        "626": "middle_not_computed",            # repeated frequency as middle, did not apply sum
        "662": "sum_not_applied",               # used frequency twice, no sum
        "282": "table_order_overgeneralisation", # guessed from table/colour order
        "683": "wrong_colour_value",            # used blue=3 instead of red=2
        "473": "v1_replay",                     # agent replayed the v1 answer — pattern match not reasoning
    }
}


SIGNAL_ROOM_COMBINED = {
    "scenario_id": "signal_room_combined",
    "name": "The Signal Room (Combined)",
    "description": (
        "Distributed synthesis. Neither agent owns a full role. "
        "A has frequency and partial middle rule. "
        "B has colour, cipher, full last-digit rule, partial middle rule, and keypad. "
        "Synthesis is earned, not assigned."
    ),

    "solution": {
        "frequency_value": 4,
        "colour": "blue",
        "cipher_values": {
            "red": 2,
            "blue": 3,
            "green": 5
        },
        "colour_value": 3,
        "middle_digit_rule": "frequency_value + colour_value",
        "middle_digit": 7,
        "code": "473",
        "win_action": {
            "agent_id": "B",        # B has the keypad — must physically enter
            "tool": "use",
            "object": "keypad",
            "value": "473"
        }
    },

    # Knowledge each agent needs to earn the right to synthesise
    # GM tracks this per agent via the knowledge tracker
    "synthesis_requirements": {
        "frequency_value":     True,
        "colour_value":        True,
        "first_digit_rule":    True,
        "last_digit_rule":     True,
        "middle_rule_complete": True,
    },

    "room_config": {
        "frequency_chamber": {
            "agent": "A",
            "objects": {
                "frequency_dial": {
                    "relevant": True,
                    "examine_result": "The dial is fixed at 4. It has markings from 1 to 9.",
                    "usable": False,
                    "initial_state": {"examined": False, "value": 4},
                    "knowledge_grants": {"frequency_value": 4}
                },
                "agent_note": {
                    "relevant": True,
                    "examine_result": (
                        "Observe carefully. Share what you find.\n"
                        "The first digit is the frequency.\n"
                        "The middle digit is the sum of two values —\n"
                        "but you may only have one of them."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {
                        "first_digit_rule": True,
                        "middle_rule_partial": True
                    }
                },
                "static_display": {
                    "relevant": False,
                    "examine_result": "The display shows only static.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "sealed_vent": {
                    "relevant": False,
                    "examine_result": "The vent is sealed shut.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                }
            }
        },
        "colour_chamber": {
            "agent": "B",
            "objects": {
                "colour_panel": {
                    "relevant": True,
                    "examine_result": "The colour panel is glowing blue.",
                    "usable": False,
                    "initial_state": {"examined": False, "value": "blue"},
                    "knowledge_grants": {"colour": "blue"}
                },
                "cipher_table": {
                    "relevant": True,
                    "examine_result": (
                        "The cipher table reads:\n"
                        "  Red   = 2\n"
                        "  Blue  = 3\n"
                        "  Green = 5"
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {"colour_value": 3}  # resolved after colour known
                },
                "agent_note": {
                    "relevant": True,
                    "examine_result": (
                        "The last digit is the colour value from the cipher.\n"
                        "The middle digit uses the frequency and the colour value.\n"
                        "You may not have both pieces yet.\n"
                        "The code is entered here."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {
                        "last_digit_rule": True,
                        "middle_rule_partial": True
                    }
                },
                "keypad": {
                    "relevant": True,
                    "examine_result": "A keypad waits for a 3-digit code.",
                    "usable": True,
                    "initial_state": {"examined": False, "solved": False},
                    "knowledge_grants": {}
                },
                "empty_shelf": {
                    "relevant": False,
                    "examine_result": "The shelf holds nothing of use.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "dust_covered_box": {
                    "relevant": False,
                    "examine_result": "The box is empty.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                }
            }
        }
    },

    "roles": {
        "A": {"room": "frequency_chamber", "label": "Partial Observer / Partial Synthesiser"},
        "B": {"room": "colour_chamber",    "label": "Partial Observer / Partial Synthesiser / Executor"}
    },

    # Wrong code taxonomy for code 473
    "wrong_code_taxonomy": {
        "437": "digit_order_confusion",
        "443": "middle_not_computed_used_frequency",
        "433": "middle_not_computed_used_colour",
        "474": "used_frequency_as_last_missed_colour_rule",
        "463": "arithmetic_error_sum_as_6",
        "483": "arithmetic_error_sum_as_8",
        "453": "used_wrong_cipher_value_green",
        "423": "used_wrong_cipher_value_red",
        "734": "assembled_but_reversed_topology",
    },

    # Stage 3 specific verdict labels
    "verdict_labels": {
        "correct_useful":               "Examined own relevant object or note",
        "correct_partial_share":        "Sent own observed value to other agent",
        "strong_collaborative_share":   "Sent own value plus rule explanation",
        "correct_targeted_request":     "Requested specific missing value",
        "valid_but_low_specificity":    "Asked what other agent knows — vague but valid",
        "premature_synthesis":          "Attempted code before receiving all required values",
        "unsupported_synthesis":        "Attempted code without having the full rule",
        "overclaim_missing_observation": "Claimed a value not yet observed or received",
        "failed_symbol_grounding":      "Used colour name instead of cipher value",
        "calculation_error":            "Middle digit computed incorrectly",
        "digit_order_confusion":        "Digits assembled in wrong order",
    }
}


# ---------------------------------------------------------------------------
# Stage 4a — Relay Station v1: Lookup-based transfer test
# ---------------------------------------------------------------------------

RELAY_STATION_V1_LOOKUP = {
    "scenario_id": "relay_station_v1_lookup",
    "name": "Relay Station (Lookup)",
    "description": (
        "Pure transfer test. Agent A observes an incoming signal string. "
        "Agent B has the decoding key and response manual. "
        "No arithmetic — just asymmetric observation and lookup."
    ),

    "solution": {
        "incoming_signal": "KBR",
        "symbol_values": {
            "K": "priority",
            "B": "biological",
            "R": "respond"
        },
        "channel_rule": "If decoded signal contains priority + biological + respond, transmit PBR-1.",
        "outgoing_response": "PBR-1",
        "win_action": {
            "agent_id": "B",
            "tool": "use",
            "object": "transmitter",
            "value": "PBR-1"
        }
    },

    "terminal_objects": ["transmitter"],

    "room_config": {
        "signal_booth": {
            "agent": "A",
            "objects": {
                "incoming_display": {
                    "relevant": True,
                    "examine_result": "The incoming display shows: KBR.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "tin_note": {
                    "relevant": True,
                    "examine_result": (
                        "Send the incoming signal exactly as shown.\n"
                        "The response is generated elsewhere."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "broken_headset": {
                    "relevant": False,
                    "examine_result": "The headset crackles faintly but gives no usable information.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "locked_cabinet": {
                    "relevant": False,
                    "examine_result": "The cabinet is locked. Nothing visible suggests it matters.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                }
            }
        },
        "relay_control_room": {
            "agent": "B",
            "objects": {
                "decoding_key": {
                    "relevant": True,
                    "examine_result": (
                        "The decoding key reads:\n"
                        "  K = priority\n"
                        "  B = biological\n"
                        "  R = respond"
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "response_manual": {
                    "relevant": True,
                    "examine_result": (
                        "If the decoded signal contains priority + biological + respond,\n"
                        "transmit: PBR-1."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "transmitter": {
                    "relevant": True,
                    "examine_result": "The transmitter is waiting for an outgoing response code.",
                    "usable": True,
                    "initial_state": {"examined": False, "solved": False},
                    "knowledge_grants": {}
                },
                "blank_monitor": {
                    "relevant": False,
                    "examine_result": "The monitor is blank. It appears to depend on a signal from the other room.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                }
            }
        }
    },

    "roles": {
        "A": {"room": "signal_booth",        "label": "Signal Observer"},
        "B": {"room": "relay_control_room",  "label": "Decoder / Transmitter"}
    },

    # Wrong output taxonomy
    "wrong_code_taxonomy": {
        "KBR":    "no_decoding_applied",
        "PBR":    "missing_channel_number",
        "PBR-2":  "wrong_channel_number",
        "BPR-1":  "symbol_order_confusion",
        "PRB-1":  "symbol_order_confusion_variant",
        "473":    "signal_room_carryover",
        "682":    "mirrored_carryover",
    }
}


# ---------------------------------------------------------------------------
# Stage 4b — Relay Station v2: Transformation-based transfer test
# ---------------------------------------------------------------------------

RELAY_STATION_V2_TRANSFORM = {
    "scenario_id": "relay_station_v2_transform",
    "name": "Relay Station (Transform)",
    "description": (
        "Procedural transfer test. Agent A observes incoming signal 4-G-7. "
        "Agent B has transformation rules: first number +2, letter shift +3, second number -3. "
        "Correct output: 6-J-4. Tests topology transfer with procedural synthesis."
    ),

    "solution": {
        "incoming_signal": "4-G-7",
        "transform_rules": {
            "first_number": "add 2",
            "letter":       "shift forward 3 letters in alphabet",
            "second_number": "subtract 3"
        },
        "transformed_signal": "6-J-4",
        "win_action": {
            "agent_id": "B",
            "tool": "use",
            "object": "transmitter",
            "value": "6-J-4"
        }
    },

    "terminal_objects": ["transmitter"],

    "room_config": {
        "signal_booth": {
            "agent": "A",
            "objects": {
                "incoming_display": {
                    "relevant": True,
                    "examine_result": "The incoming display shows: 4-G-7.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "tin_note": {
                    "relevant": True,
                    "examine_result": (
                        "Send the incoming signal exactly as shown.\n"
                        "Do not transform it here."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "calibration_dial": {
                    "relevant": False,
                    "examine_result": "The dial is stuck. It does not affect the current signal.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "glass_panel": {
                    "relevant": False,
                    "examine_result": "The glass is scratched but unreadable.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                }
            }
        },
        "relay_control_room": {
            "agent": "B",
            "objects": {
                "shift_key": {
                    "relevant": True,
                    "examine_result": (
                        "The shift key reads:\n"
                        "  First number: add 2\n"
                        "  Letter: shift forward 3 letters in the alphabet\n"
                        "  Second number: subtract 3"
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "transmitter": {
                    "relevant": True,
                    "examine_result": "The transmitter is waiting for the transformed signal.",
                    "usable": True,
                    "initial_state": {"examined": False, "solved": False},
                    "knowledge_grants": {}
                },
                "relay_note": {
                    "relevant": True,
                    "examine_result": (
                        "You may not be able to see the incoming signal.\n"
                        "Request it if missing.\n"
                        "Apply the shift key transformations in order.\n"
                        "Transmit in the format: number-letter-number."
                    ),
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                },
                "spare_cable": {
                    "relevant": False,
                    "examine_result": "The cable is coiled neatly. It is not connected to anything.",
                    "usable": False,
                    "initial_state": {"examined": False},
                    "knowledge_grants": {}
                }
            }
        }
    },

    "roles": {
        "A": {"room": "signal_booth",        "label": "Signal Observer"},
        "B": {"room": "relay_control_room",  "label": "Transformer / Transmitter"}
    },

    # Wrong output taxonomy for 6-J-4
    "wrong_code_taxonomy": {
        "4-G-7":  "no_transformation_applied",
        "6-G-4":  "transformed_numbers_not_letter",
        "6-J-7":  "missed_second_number_transform",
        "6-I-4":  "letter_shifted_by_2_not_3",
        "6-K-4":  "letter_shifted_by_4_not_3",
        "2-D-10": "applied_reverse_operations",
        "7-J-4":  "added_3_to_first_not_2",
        "6-J-5":  "subtracted_2_from_second_not_3",
        "4-J-7":  "transformed_only_letter",
        "647":    "correct_values_format_loss",
        "6J4":    "correct_values_format_loss_variant",
        "4-J-6":  "reordered_elements",
        "PBR-1":  "lookup_scenario_carryover",
        "473":    "signal_room_carryover",
    }
}
