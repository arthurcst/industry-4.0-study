#!/usr/bin/env bash
# Coleta métricas de recursos Docker durante o experimento.
# Saída: ${METRICS_HOST}/docker_stats_{EXPERIMENT_LABEL}.csv

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/docker.env"
INTERVAL="${COLLECT_INTERVAL:-0.5}"

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  set -a
  source "$ENV_FILE"
  set +a
fi

if [[ -n "${METRICS_HOST:-}" ]]; then
  METRICS_DIR="$ROOT/${METRICS_HOST#./}"
elif [[ -n "${EXPERIMENT_RUN_DIR:-}" ]]; then
  METRICS_DIR="$ROOT/${EXPERIMENT_RUN_DIR}/metrics"
else
  METRICS_DIR="$ROOT/metrics"
fi

LABEL="${EXPERIMENT_LABEL:-completa}"
OUT_FILE="$METRICS_DIR/docker_stats_${LABEL}.csv"

mkdir -p "$METRICS_DIR"

ERROR_FILE="$METRICS_DIR/docker_stats_${LABEL}.errors"
: > "$ERROR_FILE"
EVENT_FILE="$METRICS_DIR/docker_stats_${LABEL}.events"
: > "$EVENT_FILE"
: > "$METRICS_DIR/docker_stats_${LABEL}.clock.jsonl"
STOP_FILE="$METRICS_DIR/docker_stats_${LABEL}.stop"
COLLECTOR_END_FILE="$METRICS_DIR/docker_stats_${LABEL}.collector_end"
rm -f "$STOP_FILE" "$COLLECTOR_END_FILE"
OBSERVATION_FILE="$METRICS_DIR/docker_stats_${LABEL}.observation_end"
: > "$OBSERVATION_FILE"
echo "timestamp,experiment,container_id,name,cpu_perc,mem_usage,mem_perc,net_io,block_io,pids,command_start_utc,command_end_utc" > "$OUT_FILE"
trap 'exit 0' TERM INT
stats_failures=0
while true; do
  final_sample=0
  [[ -f "$STOP_FILE" ]] && final_sample=1
  if ! ids=$(docker compose -f "$ROOT/docker-compose.yml" ps -q 2>>"$ERROR_FILE"); then
    echo "docker compose ps failed" >> "$ERROR_FILE"; exit 1
  fi
  containers=()
  clock_targets=()
  while IFS= read -r id; do
    [[ -n "$id" ]] || continue
    if ! service=$(docker inspect -f '{{ index .Config.Labels "com.docker.compose.service" }}' "$id" 2>>"$ERROR_FILE"); then
      echo "docker inspect failed: $id" >> "$ERROR_FILE"; exit 1
    fi
    case "$service" in
      batch-consumer|stream-consumer) containers+=("$id"); clock_targets+=("$service=$id") ;;
      mosquitto|postgres|influxdb|grafana|metrics-db|sensor-generator) containers+=("$id") ;;
    esac
  done <<< "$ids"
  if ((${#containers[@]} == 0)); then
    echo "no experiment containers running" >> "$ERROR_FILE"; exit 1
  fi
  before_file=$(mktemp)
  if ((${#clock_targets[@]})); then
    "${RESOURCE_CLOCK_PYTHON:-python3}" "$ROOT/scripts/probe_resource_clock.py" "$before_file" SAMPLE_PLACEHOLDER before "${clock_targets[@]}" || { echo "clock probe failed" >> "$ERROR_FILE"; exit 1; }
  fi
  started=$(date -u +"%Y-%m-%dT%H:%M:%S.%NZ")
  stats_error=$(mktemp)
  if ! sample=$(docker stats --no-stream --format '{{.Container}},{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}},{{.NetIO}},{{.BlockIO}},{{.PIDs}}' "${containers[@]}" 2>"$stats_error"); then
    # Somente tolerar a corrida quando uma parada é comprovada e a nova chamada
    # para todos os contêineres restantes retorna com sucesso.
    remaining=()
    stopped=()
    for id in "${containers[@]}"; do
      if ! running=$(docker inspect -f '{{.State.Running}}' "$id" 2>>"$ERROR_FILE"); then
        cat "$stats_error" >> "$ERROR_FILE"; rm -f "$stats_error"; exit 1
      fi
      case "$running" in
        true) remaining+=("$id") ;;
        false) stopped+=("$id") ;;
        *) echo "invalid inspect state: $id" >> "$ERROR_FILE"; rm -f "$stats_error"; exit 1 ;;
      esac
    done
    if ((${#stopped[@]} == 0 || ${#remaining[@]} == 0)); then
      stats_failures=$((stats_failures + 1))
      echo "stats_attempt_failed,$started,tentativa $stats_failures/3" >> "$EVENT_FILE"
      echo "tentativa $stats_failures/3" >&2
      if ((stats_failures < 3)); then
        rm -f "$stats_error" "$before_file"
        sleep 2
        continue
      fi
      cat "$stats_error" >> "$ERROR_FILE"; echo "docker stats failed at $started" >> "$ERROR_FILE"; rm -f "$stats_error"; exit 1
    fi
    retry_started=$(date -u +"%Y-%m-%dT%H:%M:%S.%NZ")
    if ! sample=$(docker stats --no-stream --format '{{.Container}},{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}},{{.NetIO}},{{.BlockIO}},{{.PIDs}}' "${remaining[@]}" 2>>"$ERROR_FILE"); then
      cat "$stats_error" >> "$ERROR_FILE"; rm -f "$stats_error"; exit 1
    fi
    printf 'stats_retry,%s,%s,stopped=%s,diagnostic=' "$started" "$retry_started" "${stopped[*]}" >> "$EVENT_FILE"
    tr '\n' ' ' < "$stats_error" >> "$EVENT_FILE"; printf '\n' >> "$EVENT_FILE"
    containers=("${remaining[@]}")
    active_targets=()
    for target in "${clock_targets[@]}"; do
      target_id="${target#*=}"
      for id in "${remaining[@]}"; do
        [[ "$target_id" == "$id" ]] && active_targets+=("$target")
      done
    done
    clock_targets=("${active_targets[@]}")
    started="$retry_started"
  fi
  rm -f "$stats_error"
  ended=$(date -u +"%Y-%m-%dT%H:%M:%S.%NZ")
  if [[ -z "$sample" ]] || [[ $(printf '%s\n' "$sample" | wc -l) -ne ${#containers[@]} ]]; then
    echo "incomplete docker stats at $started" >> "$ERROR_FILE"; exit 1
  fi
  after_file=$(mktemp)
  if ((${#clock_targets[@]})); then
    "${RESOURCE_CLOCK_PYTHON:-python3}" "$ROOT/scripts/probe_resource_clock.py" "$after_file" "$started" after "${clock_targets[@]}" || { echo "clock probe failed" >> "$ERROR_FILE"; exit 1; }
  fi
  # Sondagem que falha porque o consumidor está parando (docker compose stop): só é
  # tolerada se a parada for comprovada em até 5 s; então a amostra desse contêiner é
  # descartada com evento. Falha em contêiner ainda em execução segue para a auditoria.
  while IFS= read -r failed_id; do
    [[ -n "$failed_id" ]] || continue
    proven=0
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      running=$(docker inspect -f '{{.State.Running}}' "$failed_id" 2>>"$ERROR_FILE") || break
      [[ "$running" == false ]] && { proven=1; break; }
      sleep 0.5
    done
    if ((proven)); then
      sample=$(printf '%s\n' "$sample" | grep -v "^$failed_id," || true)
      position=before
      grep -q "\"container_id\": \"$failed_id\", \"status\": \"error\"" "$after_file" && position=after
      sed -i "/\"container_id\": \"$failed_id\"/d" "$before_file" "$after_file"
      echo "probe_${position}_stopped,$started,stopped=$failed_id" >> "$EVENT_FILE"
    fi
  done < <(grep -ho '"container_id": "[0-9a-f]*", "status": "error"' "$before_file" "$after_file" | cut -d'"' -f4 | sort -u)
  while IFS= read -r line; do
    [[ -n "$line" ]] && echo "$started,$LABEL,$line,$started,$ended" >> "$OUT_FILE"
  done <<< "$sample"
  sed "s/SAMPLE_PLACEHOLDER/$started/g" "$before_file" >> "$METRICS_DIR/docker_stats_${LABEL}.clock.jsonl"
  cat "$after_file" >> "$METRICS_DIR/docker_stats_${LABEL}.clock.jsonl"
  rm -f "$before_file" "$after_file"
  printf '%s\n' "$ended" > "$OBSERVATION_FILE"
  stats_failures=0
  if (( final_sample )); then
    date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > "$COLLECTOR_END_FILE"
    break
  fi
  sleep "$INTERVAL"
done
