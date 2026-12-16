# tcc_comparativo

Comparativo **stream vs batch** para ingestão de dados IoT industrial (TCC Indústria 4.0).

## Arquitetura

```
Sensores (MQTT)
    │
    ├── Stream ──► async_consumer_v2.py ──► InfluxDB (escrita síncrona por retirada da fila)
    │
    └── Batch ───► batch_consumer.py ──► CSV ──► cron (5 min) ──► cronjob_executor.py ──► PostgreSQL
```

| Abordagem | Destino | Latência típica |
|-----------|---------|-----------------|
| Stream | InfluxDB (`iot_stream_{perfil}`) | medida por execução (`summary_<perfil>.json`) |
| Batch | PostgreSQL (`sensor_data_{perfil}`) | medida por execução (`summary_<perfil>.json`); limite esperado ≈ flush (≤ 60 s) + período do cron (300 s) + processamento; um disparo pulado soma 300 s |

A fase do cron em relação ao início da geração não é controlada; ela fica registrada em `batch_cycles_<perfil>.json`, com os ciclos observados, as latências máximas e os disparos pulados.

### Perfis de carga

| Cenário | Ativos | Fluxos de telemetria | Taxa teórica | Postgres | InfluxDB |
|---------|-------:|---------------------:|-------------:|----------|----------|
| `reduzida` | 25 | 60 | 62,2 msg/s | `sensor_data_reduzida` | `iot_stream_reduzida` |
| `intermediaria` | 50 | 120 | 124,4 msg/s | `sensor_data_intermediaria` | `iot_stream_intermediaria` |
| `completa` | 100 | 240 | 248,8 msg/s | `sensor_data_completa` | `iot_stream_completa` |

Todos os cenários utilizam os mesmos parâmetros de consumo. A carga é variada exclusivamente pela quantidade de ativos industriais ativos.

### Seeds das réplicas

| Réplica | Planta reduzida | Planta intermediária | Planta completa |
|----------|----------------:|---------------------:|----------------:|
| R1 | 20261101 | 20261101 | 20261101 |
| R2 | 20261102 | 20261102 | 20261102 |
| R3 | 20261103 | 20261103 | 20261103 |

As latências até a confirmação recebida pelo cliente usam a diferença entre os relógios monotônicos de criação e confirmação. Os CSVs `metrics/latency_batch.csv` e `metrics/latency_stream.csv` também mantêm os horários civis e a identidade da referência do relógio. O resumo, os histogramas e os painéis usam o intervalo monotônico; os horários civis continuam a localizar os eventos no tempo.

Na nova série, as validações curtas e as réplicas são guardadas em diretórios separados. O manifesto registra as imagens, as dependências e os arquivos usados; `images.tar` permite recuperar as imagens. Cada execução confere integridade, relógio, cobertura de recursos e volume produzido. Como critério operacional, o volume deve ficar entre 95% e 105% do valor teórico calculado, aplicado à taxa sobre a duração efetiva (do primeiro ao último evento do ledger); além disso, nenhum minuto cheio, contado do primeiro evento, pode ficar abaixo de 90% da taxa teórica, para que uma queda passageira não se dilua na média. Esses critérios não substituem a análise da taxa observada ao longo do tempo.

### Saída por run

Cada execução cria uma pasta timestampada em `runs/`:

```
runs/experimento_reduzida_YYYY_MM_DD_HH_MM/
├── batches_output_reduzida/       # CSVs aguardando processamento
├── batches_processed_reduzida/    # CSVs já ingeridos no PG
└── metrics/
    ├── docker_stats_reduzida.csv       # CPU, RAM, rede por container
    ├── summary_reduzida.json / .csv    # Totais PG/Influx, latência, taxa ativa do batch
    ├── batch_processing_reduzida.csv   # Taxa ativa por arquivo CSV
    └── latency_hist_reduzida.json      # Histogramas de latência (batch + stream)
```

---

## Como executar

### Experimento único

```bash
./start_experiment.sh reduzida --seed 20261101 # execução isolada, sem apagar dados anteriores
```

O script faz tudo em sequência:
1. Ativa o perfil (`docker.env`)
2. Cria a pasta `runs/experimento_{perfil}_YYYY_MM_DD_HH_MM_SS/` e recursos isolados para a execução
3. `docker compose build` + sobe infra e consumidores
4. Cria tabela PG e bucket InfluxDB (`setup_experiment.py`)
5. Inicia coleta de `docker stats` em background
6. Roda o gerador por **1 hora**
7. Aguarda 10 min de buffer (cron processa os últimos CSVs)
8. Para os consumidores, exporta as métricas e confere totais; identificadores são conferidos entre o ledger do gerador e os CSVs de confirmação; nos bancos a conferência é por conteúdo (multiconjunto), sem identidade por evento
9. Mantém Postgres, Influx e Grafana em execução; se a validação falhar, a série é interrompida

### Série completa (9 runs, 3 por cenário)

```bash
./run_all_experiments.sh                                  # 3 × (reduzida, intermediaria, completa) = 9 runs (~11 horas)
./run_all_experiments.sh --workloads intermediaria,completa # só esses dois cenários
./run_all_experiments.sh --runs 1          # 1 run por workload
./run_all_experiments.sh --dry-run         # valida a sequência sem executar
```

Logs individuais e master log salvos em `logs/`.

---

## Variáveis principais (`docker.env`)

| Variável | Padrão | Descrição |
|----------|--------|-----------|
| `EXPERIMENT_LABEL` | `completa` | Identificador do cenário |
| `EXECUTION_TIME_SECONDS` | `3600` | Duração do gerador |
| `ACTIVE_ASSET_COUNT` | `100` | Quantidade de ativos industriais simulados |
| `EXPERIMENT_SEED` | `20261101` | Seed determinística dos valores e identificadores gerados |
| `PG_TABLE` | `sensor_data_completa` | Tabela destino no PostgreSQL |
| `INFLUXDB_BUCKET` | `iot_stream_completa` | Bucket destino no InfluxDB |
| `BATCH_OUTPUT_HOST` | — | Pasta no host para CSVs pendentes |
| `BATCH_PROCESSED_HOST` | — | Pasta no host para CSVs processados |
| `STREAM_WORKER_COUNT` | `1` | Workers paralelos, mantidos constantes entre os cenários |
| `STREAM_QUEUE_MAXSIZE` | `200000` | Capacidade máxima da fila de mensagens |
| `STREAM_DRAIN_BATCH_SIZE` | `3000` | Máximo de mensagens retiradas da fila por operação |
| `STREAM_DRAIN_TIMEOUT_S` | `0.05` | Espera máxima inicial quando a fila está vazia |

---

## Grafana

Após subir o stack, acesse **http://localhost:5005** (`admin` / `admin`).

O dashboard **TCC — Stream vs Batch** exibe a taxa de confirmações e a latência até a confirmação para a execução ativa. Os seletores devem corresponder ao cenário ativo; não permitem consultar execuções anteriores. A fonte auxiliar `metrics-db` lê os CSVs da execução sem alterá-los e não armazena os dados em seu banco temporário. A atualização a cada 30 segundos e as leituras dos arquivos consomem recursos da máquina e podem interferir nas medições. Os painéis são provisionados automaticamente via `grafana/provisioning/`.

### Vazão de confirmações

Cada execução válida exporta `confirmation_throughput_<perfil>.csv`, com contagens de confirmações e taxas por segundo nas mesmas janelas para batch e stream. As janelas são semifechadas, de até 1 s; a duração real e a indicação de janela parcial constam no arquivo. Cada fase começa uma nova sequência de janelas. Zeros indicam ausência de confirmações em uma janela de uma coleta reconciliada.

A fase `geracao` começa imediatamente antes da criação das threads do gerador e termina após todas serem encerradas. Esses marcos descrevem a execução global, não a sincronização ou duração exata de cada thread; conexões e desligamento estão incluídos. A duração e o início por ativo vêm do ledger de geração e ficam em `workload_audit.json`, onde a faixa de 95–105% é aplicada à taxa sobre a duração efetiva (do primeiro ao último evento do ledger). A fase `drenagem` termina no primeiro dos marcos emitidos pelos consumidores durante seu encerramento normal. O batch descarrega o buffer, para o serviço cron e espera pelo lock compartilhado com o processamento de confirmações antes de emitir o marco. Se a parada falhar, o processo falha e a execução não é exportada. Se houver qualquer confirmação no limite comum ou depois dele, a exportação falha com diagnóstico, sem descartar registros. As contagens nas janelas precisam somar todas as confirmações reconciliadas; nenhuma janela é extrapolada para além da cobertura comum. Os marcos e confirmações devem compartilhar o mesmo identificador de relógio. O exportador exige a reconciliação existente das contagens e dos identificadores nos CSVs de confirmação; ela não verifica os identificadores ou valores gravados nos bancos. As imagens são verificadas antes de iniciar a carga e devem conter os arquivos de instrumentação correspondentes às fontes; arquivos ausentes, inconsistentes, relógios diferentes ou marcos ausentes impedem a exportação, em vez de produzir zeros inferidos. Runs antigos sem marcos não são reconstruídos.

`batch_processing_<perfil>.csv` e `batch_processing.active_rate_records_per_s` no resumo representam a taxa ativa de processamento do lote: registros divididos pelo tempo de processamento, sem espera entre ciclos. Essa taxa não é comparada com o stream; a vazão é a de `confirmation_throughput_<perfil>.csv`.

O orquestrador aguarda até 60 s pela parada dos consumidores. Se o cron ou outro componente não encerrar nesse prazo, o container pode ser terminado à força: o código de saída diferente de zero interrompe a validação e exportação. Os arquivos já gravados na pasta da execução são preservados para diagnóstico; a execução deve ser considerada incompleta.

### Limites da coleta de recursos

- A espera por recursos só existe com `-AguardarRecursos` em `scripts/run_validated_cycle.ps1`; ela olha apenas o host (RAM, margem de commit, CPU), não o Docker nem o disco. Lance a série, e qualquer retomada, com essa opção.
- Grafana e `metrics-db` são amostrados, mas não exigidos pela auditoria, porque não fazem parte dos pipelines.
- A associação entre os marcos monotônicos e `StartedAt`/`FinishedAt` dos containers é feita pelo relógio civil, com tolerância de 30 s.
- Uma sondagem de relógio acima de 1000 ms reprova a execução; a duração das sondagens ainda não foi medida.
- Não há série temporal do host nem coleta de eventos do Windows (`host_before.json` é um instantâneo); a interrupção de 04/11 não tem causa estabelecida.
- São amostras pontuais, com lacuna máxima de 30 s: picos não são observados.

### Ledger de geração v1

Cada execução cria exclusivamente `generation_ledger_v1.jsonl` no diretório de métricas. O arquivo contém cabeçalho versionado, evento com todos os campos originais antes do publish, resultado local por UUID e rodapé somente em execução válida. O código local zero significa aceitação pela biblioteca MQTT, não PUBACK nem persistência. O SHA-256 do rodapé cobre os bytes UTF-8 exatos de todas as linhas anteriores, incluindo cada LF; contagens e correspondência dos UUIDs devem ser verificadas. O gerador também conta os PUBACKs e reprova a execução se o total confirmado pelo broker divergir do aceito localmente; o PUBACK prova aceitação pelo broker, não entrega aos consumidores, que continua comprovada pelos CSVs de confirmação e pela auditoria. Sem rodapé íntegro, ou com falha de publicação, a execução é inválida. A escrita sincronizada e o flush por registro acrescentam custo ao gerador; esta instrumentação constitui uma nova versão experimental e seus resultados não devem ser misturados às séries anteriores.

O cancelamento após uma falha é cooperativo: tarefas em espera ou já em andamento podem levar tempo para parar, e outra thread pode publicar antes de observar o cancelamento. Os tempos registrados incluem a contenção pelo lock e a escrita e flush do ledger antes da publicação; compare esses resultados apenas com execuções instrumentadas da mesma versão.

A escala de 896 mil eventos só foi exercitada offline (`runs/synthetic_audit_scale_895680.json`).

Uma colisão de ponto no InfluxDB exigiria dois eventos do mesmo fluxo no mesmo milissegundo de relógio civil; com fluxos únicos e período ≥ 0,5 s isso só ocorre com salto do relógio, e a auditoria de persistência reprova a execução nesse caso. O commit no PostgreSQL e o registro de confirmação não são atômicos: uma falha entre os dois é detectada (`scripts/validate_experiment.py:40-41` e auditoria de persistência), não evitada.
