#!/usr/bin/env bash
# Equivalente Linux de run_validated_cycle.ps1 (mesmos modos, status e ordem).
# Uso: scripts/run_validated_cycle.sh [--aguardar-recursos] [--nova-serie --series-id serie_X --manifest caminho]
#                                     [--retomar-completa [--primeira-replica N]]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Evita suspensão (inclusive pela tampa) durante o ciclo, como SetThreadExecutionState no Windows.
if [[ -z "${EXPERIMENT_INHIBITED:-}" ]]; then
  EXPERIMENT_INHIBITED=1 exec systemd-inhibit --what=sleep:idle:handle-lid-switch --who=tcc_comparativo \
    --why="Ciclo experimental do TCC" --mode=block bash "$0" "$@"
fi

RETOMAR=0 PRIMEIRA=1 AGUARDAR=0 NOVA=0 SERIES_ID="" MANIFEST=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --retomar-completa) RETOMAR=1; shift ;;
    --primeira-replica) PRIMEIRA="${2:-}"; shift 2 ;;
    --aguardar-recursos) AGUARDAR=1; shift ;;
    --nova-serie) NOVA=1; shift ;;
    --series-id) SERIES_ID="${2:-}"; shift 2 ;;
    --manifest) MANIFEST="${2:-}"; shift 2 ;;
    *) echo "Argumento desconhecido: $1"; exit 1 ;;
  esac
done
[[ "$PRIMEIRA" =~ ^[1-3]$ ]] || { echo "--primeira-replica deve estar entre 1 e 3"; exit 1; }

if (( NOVA )); then STATUS=logs/nova_serie_status.txt
elif (( RETOMAR )) && (( PRIMEIRA == 3 )); then STATUS=logs/repeticao_terceira_status.txt
elif (( RETOMAR )) && (( PRIMEIRA > 1 )); then STATUS=logs/retomada_restantes_status.txt
elif (( RETOMAR )); then STATUS=logs/retomada_status.txt
else STATUS=logs/ciclo_status.txt; fi
STATUS="$ROOT/$STATUS"

status() { printf '%s %s\n' "$(date -Iseconds)" "$1" > "$STATUS" || echo "Não foi possível atualizar o estado em $STATUS" >&2; }
fail() { status "FALHA: $1"; echo "$1" >&2; exit 1; }
wait_resources() { (( AGUARDAR )) || return 0; python3 -I "$ROOT/scripts/host_resources.py" wait "$STATUS" || fail "Recursos indisponíveis"; }

if (( AGUARDAR )); then export EXPERIMENT_WAIT_RESOURCES=1 EXPERIMENT_STATUS_PATH="$STATUS"; else unset EXPERIMENT_WAIT_RESOURCES; fi

validate() {
  for profile in "$@"; do
    wait_resources
    status "Validando planta $profile"
    bash start_experiment.sh "$profile" --seed 20261101 || fail "Validacao de $profile falhou (codigo $?)."
  done
}

if (( NOVA )); then
  [[ "$SERIES_ID" =~ ^serie_[a-zA-Z0-9_]+$ && -e "$MANIFEST" ]] || fail "Série ou manifesto inválido"
  export EXPERIMENT_MANIFEST="$MANIFEST" EXPERIMENT_REUSE_IMAGES=1 EXPERIMENT_RUN_ROOT="runs/$SERIES_ID/validacoes" EXPERIMENT_TEST_DURATION_SECONDS=60
  unset COLLECT_DURATION_SECONDS COLLECT_EXTRA_SECONDS COLLECT_INTERVAL
  validate reduzida intermediaria completa
  unset EXPERIMENT_TEST_DURATION_SECONDS COLLECT_EXTRA_SECONDS COLLECT_INTERVAL
  export EXPERIMENT_RUN_ROOT="runs/$SERIES_ID/replicas"
  status "Validacoes concluidas; iniciando as nove replicas"
  bash run_all_experiments.sh || fail "Ciclo interrompido (codigo $?)."
elif (( RETOMAR )); then
  unset EXPERIMENT_TEST_DURATION_SECONDS COLLECT_EXTRA_SECONDS COLLECT_INTERVAL
  export EXPERIMENT_REUSE_IMAGES=1
  status "Iniciando planta completa a partir da replica $PRIMEIRA"
  bash run_all_experiments.sh --workloads completa --start-run "$PRIMEIRA" || fail "Ciclo interrompido (codigo $?)."
else
  export EXPERIMENT_TEST_DURATION_SECONDS=60
  validate intermediaria completa
  unset EXPERIMENT_TEST_DURATION_SECONDS COLLECT_EXTRA_SECONDS COLLECT_INTERVAL
  status "Validacoes concluidas; iniciando as nove execucoes"
  bash run_all_experiments.sh || fail "Ciclo interrompido (codigo $?)."
fi
status "Ciclo concluido e validado"
