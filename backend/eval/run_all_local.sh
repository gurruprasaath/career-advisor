#!/bin/bash
# Full local evaluation (Ollama / Qwen2.5-7B-Instruct): system, ablations, baselines
cd "$(dirname "$0")/.."
PY=.venv/Scripts/python.exe
$PY -m eval.run_matrix --llm local --conditions full --pairs all
$PY -m eval.run_matrix --llm local --conditions no_verifier,no_rule_caps,no_retrieval --pairs ablation
$PY -m eval.run_matrix --llm local --conditions single_prompt,popularity --pairs all
echo ALL-DONE
