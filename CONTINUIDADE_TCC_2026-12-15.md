# Continuidade do TCC

Registro de apoio antes da formatação, em 15/12/2026. Não substitui o histórico da conversa nem os arquivos originais.

## Objetivo e decisões
Comparar abordagens batch e stream para ingestão de telemetria industrial, adaptando o trabalho às observações do professor, com rigor e sem afirmações infundadas. A planta tem cenários de 25, 50 e 100 ativos; respectivamente 60, 120 e 240 fluxos e taxas nominais de 62,2, 124,4 e 248,8 mensagens/s. São previstas três réplicas de 60 minutos por cenário, com seeds 20261101, 20261102 e 20261103. A seed reproduz sequências pseudoaleatórias previstas, mas não horários reais ou ordem de chegada. Latência é medida até a confirmação de persistência com relógio monotônico; os horários civis identificam eventos. Validar os três cenários com bancos reais antes das nove réplicas.

## Estado
- Repositório: https://github.com/arthurcst/industry-4.0-study, commit publicado 0dd4bcdaf77878bdf79bf21592155d04e7b79929.
- Resultados, logs, configurações locais, manifesto e cópias de fontes ficam em industry-4.0-study/tcc_comparativo/. A pasta runs é ignorada pelo Git.
- A última tentativa registrada, em 11/11/2026, não iniciou por falta de recursos durante os 30 minutos. Em 11/12, três amostras atenderam os limites; isso não garante capacidade futura.
- Em 15/12/2026, runs/serie_monotonic_20261106_213546/ambiente/images.tar não foi encontrado. No Docker local, a imagem do gerador estava presente, mas as imagens batch e stream não foram encontradas pelos nomes locais. Investigar e preservar outras cópias antes de formatar; não presumir recuperação exata.
- O Git local não conseguiu ler o commit pai a556e9b; a comparação foi recuperada em clone separado do GitHub. Em 15/12/2026, docker.env estava modificado e exploratoria.ipynb e exploratoria_v2.ipynb apareciam como excluídos localmente. Não restaurar nem descartar sem conferir com o usuário.

## Questão pendente
Investigar a substituição da planta inspirada em jogo por cenário de processamento de minério fundamentado em dados reais. A pesquisa não foi concluída. Pontos de partida: https://www.kaggle.com/datasets/edumagalhaes/quality-prediction-in-a-mining-process e https://openmv.net/info/flotation-cell. Verificar origem, licença, campos, unidades, frequências, limitações, rastreabilidade e validação; separar replay de dados de simulação física. Não alterar o experimento nem iniciar a série antes da decisão metodológica com o usuário.

## Artigo
Documento informado: https://docs.google.com/document/d/1t18H4GxaJ5KaEnbrxFW2ByBddDmwqCBFDzLJVnP1vAo/edit. Verificar seu conteúdo atual antes de alterações.