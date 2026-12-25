#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${BT_VALIDATOR_HOTKEY_JSON:-}" ]]; then
  echo "ERROR: BT_VALIDATOR_HOTKEY_JSON is not set" >&2
  exit 1
fi

if [[ -z "${BT_COLDKEYPUB_JSON:-}" ]]; then
  echo "ERROR: BT_COLDKEYPUB_JSON is not set" >&2
  exit 1
fi

WALLET_ROOT="${GLASSBOX_WALLET_PATH:-/root/.bittensor/wallets}"
mkdir -p "$WALLET_ROOT/testnet_owner/hotkeys"
chmod 700 "$WALLET_ROOT" "$WALLET_ROOT/testnet_owner" "$WALLET_ROOT/testnet_owner/hotkeys"

(
  umask 077
  printf '%s' "$BT_VALIDATOR_HOTKEY_JSON" > "$WALLET_ROOT/testnet_owner/hotkeys/default"
)
chmod 600 "$WALLET_ROOT/testnet_owner/hotkeys/default"

printf '%s' "$BT_COLDKEYPUB_JSON" > "$WALLET_ROOT/testnet_owner/coldkeypub.txt"
chmod 644 "$WALLET_ROOT/testnet_owner/coldkeypub.txt"

unset BT_VALIDATOR_HOTKEY_JSON BT_COLDKEYPUB_JSON

AUDIT_OUT="${GLASSBOX_AUDIT_OUT:-/data/audit-bundles}"
mkdir -p "$AUDIT_OUT"

NETWORK="${GLASSBOX_NETWORK:-test}"
NETUID="${GLASSBOX_NETUID:-768}"
HOST="0.0.0.0"
PORT="${PORT:-8091}"
DIFFICULTY="${GLASSBOX_DIFFICULTY:-hard}"
COMMIT_WINDOW="${GLASSBOX_COMMIT_WINDOW:-360}"
REVEAL_WINDOW="${GLASSBOX_REVEAL_WINDOW:-60}"
ROUND_INTERVAL="${GLASSBOX_ROUND_INTERVAL:-900}"
SCORE_WINDOW="${GLASSBOX_SCORE_WINDOW:-10}"
SCORE_HISTORY="${GLASSBOX_SCORE_HISTORY:-/data/score_history.json}"
mkdir -p "$(dirname "$SCORE_HISTORY")"

echo "GlassBox validator starting: network=${NETWORK} netuid=${NETUID} host=${HOST} port=${PORT} difficulty=${DIFFICULTY} commit_window=${COMMIT_WINDOW} reveal_window=${REVEAL_WINDOW} round_interval=${ROUND_INTERVAL} audit_out=${AUDIT_OUT} score_window=${SCORE_WINDOW} score_history=${SCORE_HISTORY}"

exec python -m glassbox validator serve \
  --network "$NETWORK" \
  --netuid "$NETUID" \
  --wallet-name testnet_owner \
  --hotkey default \
  --wallet-path "$WALLET_ROOT" \
  --host "$HOST" \
  --port "$PORT" \
  --difficulty "$DIFFICULTY" \
  --commit-window "$COMMIT_WINDOW" \
  --reveal-window "$REVEAL_WINDOW" \
  --round-interval "$ROUND_INTERVAL" \
  --rounds 0 \
  --audit-out "$AUDIT_OUT" \
  --score-window "$SCORE_WINDOW" \
  --score-history "$SCORE_HISTORY"
