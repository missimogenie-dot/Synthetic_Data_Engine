![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-13+-316192.svg)
![Models](https://img.shields.io/badge/models-7%20providers-7b61ff.svg)
![Status](https://img.shields.io/badge/status-active%20research-00e5ff.svg)

# Synthetic Data Engine

Synthetic Data Engine is a game-based environment for generating labelled multi-agent behavioural training data. Two model agents play compact asymmetric-information games under a deterministic Game Master that controls perception, validates every action, records outcomes, and produces labelled behavioural traces. The novel part is that the system does not only ask whether a model solved a task; it records how collaboration happened, where knowledge moved, when synthesis was justified, and how agents behaved under partial information.

## Why Games?

Games give agentic evaluation a controlled world with rules, hidden state, win conditions, and failure modes. Instead of scoring free-form chat after the fact, the Game Master knows the ground truth from the beginning and mediates every action. This makes it possible to label behaviours such as correct observation, incomplete communication, premature synthesis, impossible tool use, instability, recovery, and final success.

The scenarios are deliberately small, but they are not trivial. Each one tests a different collaboration shape: observation transfer, role reversal, rule assembly, lookup, and procedural transformation. This lets the same model pair be compared across a repeatable arc, and it lets smaller models be trained or evaluated on the behavioural signatures of stronger agents without relying on a vague transcript.

## What It Produces

The engine writes structured session data into Postgres: sessions, world state, action logs, agent memory, and training signals. Each agent action is labelled with a GM verdict and training score, producing data for fine-tuning, behavioural analysis, and model comparison.

It also produces behavioural signatures: win rate, turn count, score by agent, scratch use, messaging behaviour, instability warnings, recovery events, premature synthesis, impossible actions, and per-model progress over repeated runs or labelled epochs.

## Quick Start

```powershell
cd "C:\BOTS\Threshold\Synthetic Data Engine"
python -m pip install psycopg2-binary python-dotenv
createdb synthetic_engine
psql synthetic_engine < schema.sql
copy provider_examples.env .env
notepad .env
python test_gm.py --dbname synthetic_engine --user postgres
python run_agents.py --scenario v1 --preset-a openai --preset-b anthropic --run-label baseline
python run_arc.py --preset-a openai --preset-b anthropic --run-label epoch --repeat 1
python report.py
```

If `psql` is not on PATH, run `schema.sql` through your Postgres client, or apply migrations from Python as needed.

## The Five Scenarios

The arc starts with **Signal Room v1**, where Agent A observes signal values and Agent B holds the cipher and terminal action. **Signal Room Mirrored** swaps roles and changes values to test transfer rather than memorisation. **Signal Room Combined** adds explicit knowledge tracking and synthesis requirements so the GM can judge whether a final answer was justified.

The final two scenarios move out of the original room pattern. **Relay Station Lookup** asks one agent to transmit a raw symbol string so the other can decode and respond. **Relay Station Transform** requires procedural transformation of a signal, testing whether models can transfer the collaboration pattern to a new domain.

Each arc run generates a complete labelled session dataset — GM verdicts, training signals, and behavioural traces — queryable from Postgres and exportable via the HTML report.

## Adding Models

Models are configured per agent with providers and model names:

```env
SDE_PROVIDER_A=gemini
SDE_MODEL_A=gemini-3.1-flash-lite

SDE_PROVIDER_B=grok
SDE_MODEL_B=grok-4.3
```

Supported provider names:

```text
openai
anthropic
gemini
deepseek
grok
xai
mistral
cohere
```

Required API key variables depend on the provider:

```env
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
GEMINI_API_KEY=...
DEEPSEEK_API_KEY=...
XAI_API_KEY=...
MISTRAL_API_KEY=...
COHERE_API_KEY=...
```

You can also use presets:

```powershell
python run_agents.py --scenario relay-v1 --preset-a gemini --preset-b grok
python run_arc.py --preset-a cohere --preset-b mistral --run-label enterprise_pair
```

On Windows, `run_with_presets.bat` provides an interactive launcher, including queued comparison pairs.

## Generating a Report

```powershell
python report.py
```

Useful filters:

```powershell
python report.py --list-runs
python report.py --run-label epoch_001
python report.py --model gemini
```

The report is written to `report.html`.

## Citing This Work

```bibtex
@software{synthetic_data_engine,
  title        = {Synthetic Data Engine: Game-Based Multi-Agent Behaviour Generation},
  author       = {Immie Kennedy},
  year         = {2026},
  url          = {https://github.com/missimogenie-dot/Synthetic_Data_Engine},
  note         = {Game Master mediated multi-agent scenarios for behavioural training data and model comparison}
}
```

## License

MIT
