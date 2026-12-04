# Plan 003 — Histórico das publicações capturadas

Spec: [spec.md](./spec.md)

- **Status**: Aprovado (2026-12-03)

## Resumo

O histórico fica num **Postgres gerenciado (Neon, plano gratuito)**, com esquema versionado por migrações, permissões mínimas por função, testes contra um Postgres real e backup semanal com restauração testada. O app não muda: continua lendo o conteúdo estático (ADR 0001).

### O que os dados reais mostram

Medido em 2026-12-03, nos logs e nos 8 dias publicados:

| Medida | Valor | Efeito no plano |
|---|---|---|
| Itens coletados por execução | 636 a 1.044 | Volume calculado com 1.000 por dia |
| Cards por dia | 74 a 109 | — |
| Cards que já tinham saído em dia anterior | **183 de 694 (26%)**; 67 de 104 em 29/11 | A H4 vem logo depois da gravação |
| Custo do LLM por execução | ~US$ 0,024 (~US$ 0,75/mês) | Sobra orçamento |
| Fontes com falha em 02/12 | 8 do arXiv na mesma execução | Confirma a necessidade da H3 |

## Stack

| Camada | Escolha | Motivo |
|---|---|---|
| Banco | Postgres no Neon | Relacional, com transações e busca textual; padrão de mercado, sem prender a um fornecedor |
| Acesso | SQLAlchemy Core 2 + psycopg 3 | Consultas tipadas (mypy strict), sem o peso de um ORM |
| Migrações | Alembic | Esquema versionado, reversível e conferido no CI |
| Desenvolvimento e testes | Postgres em contêiner, na mesma versão principal da produção | Sem custo e sem diferença de comportamento |
| Backup | `pg_dump` criptografado com `age` (chave pública) | O CI consegue criptografar, mas não abrir |

### Alternativas (ADR 0008)

Preços e cotas consultados em 2026-12-03 nas páginas oficiais.

| Opção | A favor | Contra |
|---|---|---|
| **Neon Free** (escolhida) | 1 GB; não pausa por inatividade; 10 branches; próximo plano sem mensalidade mínima | Restauração instantânea de só 6 h: exige backup próprio |
| Supabase Free | Traz API e painel | 500 MB; pausa após 1 semana parado; sem backup; próximo plano custa US$ 25/mês |
| Arquivos em repositório privado (1ª versão deste plano) | US$ 0 | Sem consultas, restrições ou exclusão real; exigia pacote criptografado e índice próprio |
| SQLite hospedado (Turso, D1) | Leve | Menos portável e com menos controle de permissões |

### Custo e volume

Estimativa no pior caso (todo item coletado é novo): ~340 MB de dados brutos, estáveis em 180 dias, mais ~200 MB por ano de dados permanentes, mais índices. O plano gratuito duraria **cerca de 2 anos e meio**. Depois, o plano Launch custaria perto de US$ 0,85/mês (1 GB a US$ 0,35, mais computação), dentro do teto de US$ 1 (RNF-201).

O plano gratuito não gera cobrança: ao atingir 1 GB, ele bloqueia novas escritas e mantém as leituras. Como o histórico nunca impede a publicação (RNF-207), o app não é afetado. Um alerta sai aos 80%.

## Arquitetura

```
             job generate                                  job publish        job confirm (novo)
fontes → coleta → janela → dedupe → sem repetidos → LLM → site/ ─► gh-pages ─► lê o latest.json público
            │                           ▲            │                              │
            │                 cards dos últimos 7 d  │                              │
            ▼                           │            ▼                              ▼
       runs (início) ─────────── Postgres (Neon) ── run_results, itens, dia ── publications
                                        │
                     mantenedor: python -m one_percent history <comando>
```

- **Porta `HistoryStore`**, com `PostgresHistoryStore` e `NullHistoryStore` (histórico desligado, indisponível ou execução `--fake`). O domínio não conhece SQL.
- **Etapas separadas**: `run_pipeline` vira `collect_stage` + `process_stage`. Cada etapa devolve também a decisão sobre cada item; o reprocessamento reusa só a segunda.
- **Início e fim em linhas diferentes**: uma execução interrompida aparece como início sem resultado, em vez de sumir. O resultado é gravado numa única transação.
- **Confirmação pelo conteúdo**: `history confirm` baixa o `latest.json` público, calcula o hash e marca como publicado o dia com o mesmo hash. É idempotente: se falhar, a execução seguinte confirma (H1-7).
- **Falha isolada** (RNF-207): conexão com limite de 10 s e gravação com limite total de 60 s, em até 3 tentativas. Se falhar, sai um alerta e o dia é publicado normalmente. A conexão fica fechada enquanto o LLM trabalha.

## Estrutura de pastas

```
pipeline/
├── alembic.ini
├── compose.yaml               # Postgres local
├── src/one_percent/
│   ├── pipeline.py            # collect_stage / process_stage
│   ├── domain/
│   │   ├── dedupe.py          # devolve os grupos; exclude_published()
│   │   ├── decisions.py       # Decision e o motivo de cada descarte
│   │   └── budget.py          # custo acumulado e projeção do mês
│   └── history/
│       ├── store.py           # porta HistoryStore e NullHistoryStore
│       ├── postgres.py        # implementação
│       ├── schema.py          # tabelas (SQLAlchemy Core)
│       ├── queries.py         # consultas do mantenedor
│       ├── site.py            # leitura do site público (latest.json, daily/)
│       ├── confirm.py         # confirmação pelo hash do latest.json
│       ├── site_import.py     # importa os dias ainda publicados
│       ├── provision.py       # funções, senhas e secrets numa só execução
│       ├── cli.py             # comandos `history`
│       └── migrations/
└── tests/integration/history/ # contra Postgres real
.github/workflows/{db-migrate,db-backup}.yml
docs/adr/0008-historico-em-postgres.md
docs/ops/historico.md          # configuração, restauração, troca de credenciais
```

## Modelo de dados

| Tabela | Conteúdo | Retenção |
|---|---|---|
| `runs` | id, id externo único, gatilho, data do conteúdo, versão do pipeline, parâmetros (`jsonb`), execução de origem | sem prazo |
| `run_results` | estado, motivo, contagens, tokens, custo (nulo = desconhecido), alertas | sem prazo |
| `source_failures` | execução, fonte, motivo, tentativas | sem prazo |
| `items` | identidade estável (`card_id`) e URL canônica | enquanto referenciado |
| `item_contents` | o que a fonte entregou, único por hash: o mesmo texto em 7 dias ocupa uma linha | 180 dias; publicado: sem prazo |
| `observations` | execução + conteúdo: decisão, item relacionado, posição, pontuação, popularidade | 180 dias; publicado: sem prazo |
| `summaries` | modelo, versão do prompt, resposta original, texto final, erros, encurtamentos, tokens | 180 dias; publicado: sem prazo |
| `days` | o JSON do dia **como texto**, idêntico ao publicado, com hash, `schemaVersion` e hash do contrato | sem prazo |
| `published_cards` | card do dia ligado ao item e ao resumo de origem | sem prazo |
| `publications` | confirmação de que o dia chegou ao app | sem prazo |
| `card_reviews` | avaliação de qualidade | sem prazo |

- Decisões possíveis: `card`, `out_of_window`, `duplicate`, `already_published`, `below_rank`, `over_item_limit`, `no_summary`, `invalid_summary`, `invalid_card`.
- O estado "publicada" vem da existência de uma linha em `publications`.
- Busca: colunas `tsvector` geradas com índice GIN, em `portuguese` para cards e `simple` para itens, que vêm em vários idiomas.

### Sem repetir dias anteriores (H4)

`exclude_published` atua **depois** do dedupe e **antes** do ranking, para que outros candidatos ocupem as vagas. O grupo inteiro sai se qualquer item dele casar, por URL ou título original, com um card publicado na janela. Só contam dias anteriores e confirmados, então repetir a execução do mesmo dia não esvazia o feed.

Como ficou (T330/T331):

- `domain/published.py` tem `exclude_published(groups, published, today, window_days)`. Casa por URL canônica ou `card_id`, ou por título semelhante na mesma subárea, com a tokenização e o limiar de `dedupe.py` (`title_tokens`, `similar_titles`). Só contam dias em `[hoje - janela, ontem]`; janela 0 desliga.
- O título comparado é o original: `item_contents.title`, senão `published_cards.original_title`, senão `title` (dias importados). O `HistoryStore.published_since(first, last)` entrega isso numa leitura só, só de dias com `publications`.
- A leitura passa pelo `GuardedHistoryStore`: se falhar, o dia sai sem a comparação, com alerta, e `compared_with_history` fica `False`. `True` quando havia dias para comparar; nulo com janela 0 ou sem dias na janela.
- O item mantido de cada grupo removido recebe `already_published`, com a data do card anterior em `ItemDecision.previous_date`. Os duplicados do grupo seguem como `duplicate`.
- Desvio: a data do card anterior ainda não é gravada em `observations` (ver decisões pendentes do relatório da T331); sem migração nova, ela só se deduz pelo item (casamento por URL).

### Configuração (`pipeline.yaml`)

```yaml
history:
  repeat_window_days: 7     # 0 desliga a comparação
  raw_retention_days: 180
  quota_mb: 1000
  quota_alert_ratio: 0.8
budget:
  projection_min_days: 3    # com menos dias de histórico, vale a regra da spec 002
```

O endereço do banco vem de `HISTORY_DATABASE_URL`. Sem ele, o pipeline roda como hoje.

### Comandos

`history day | cost | sources | ops | versions | search | sample | review | export | import-site | confirm | purge | provision`, todos com `--json` (exceto `day`, que já imprime o JSON do dia, e `provision`).

- **`provision`** (ativação, T322): com o endereço do dono do banco (`HISTORY_ADMIN_URL`), roda `roles.sql`, troca a senha de cada função e cadastra `HISTORY_DATABASE_URL` (repositório) e `HISTORY_MIGRATION_URL` (ambiente `production`) com `gh secret set`, pela entrada padrão. Cria o ambiente `production` (autor como revisor, só `main`) se não existir. Usa o host direto do Neon (o `-pooler` recusa os limites de tempo). Não imprime nem grava senhas; rodar de novo troca as senhas.
- **`confirm`** espera até 5 min o Pages servir o dia gravado, só se houver um dia recente por confirmar. **`import-site`** roda em toda execução, depois do `confirm`, e grava os dias de `daily/` que faltam (também recupera dias perdidos por falha do banco).

- **Reprocessar** (H5): `reprocess RUN --settings outro.yaml`, na máquina do mantenedor. Mantém a data de referência original para as janelas e grava uma nova versão do dia.
- **Republicar** (H5-3): entrada `republish_run` no workflow diário. Só aceita o dia atual, valida de novo e não chama o LLM.

## Segurança

| Função no banco | Pode | Onde fica a credencial |
|---|---|---|
| `history_owner` | Alterar o esquema | Ambiente `production` do GitHub, com aprovação manual |
| `history_writer` | Ler e inserir. Não altera nem apaga | Secret do workflow diário, só nos passos que usam |
| `history_reader` | Ler | Workflow de backup |

- A retenção roda por uma função do banco (`purge_expired`), que só apaga dados brutos vencidos e recusa prazos menores que 30 dias. Assim, quem insere não ganha permissão de apagar (RNF-210).
- TLS com verificação do certificado, consultas sempre parametrizadas e endereço do banco fora de logs e mensagens de erro.
- Risco aceito: o passo que processa conteúdo externo tem a credencial `history_writer`. Se vazar, permite ler conteúdo público e inserir linhas, mas não apagar o histórico.

## Operação

- **Migrações**: `db-migrate.yml`, manual e com aprovação. Mudanças em duas fases (acrescentar, depois remover), para que a versão anterior do pipeline continue funcionando. Esquema diferente do esperado conta como histórico indisponível.
- **Backup**: semanal. Faz o dump, **restaura num Postgres temporário e confere as contagens**, e só então criptografa e guarda por 90 dias como artefato. O artefato fica no repositório público, mas só abre com a chave privada, que fica com o autor.
- **Alertas**: cota, custo do mês, histórico indisponível e fonte com 3 falhas seguidas, como avisos na execução do GitHub Actions.

## Estratégia de testes

| Tipo | O que cobre | Ferramenta |
|---|---|---|
| Unitário | decisões por etapa, `exclude_published`, projeção de custo, configuração | pytest, com um `HistoryStore` em memória |
| Contrato da porta | a mesma bateria contra a versão em memória e o Postgres | pytest |
| Integração | transações, idempotência, permissões de cada função, retenção, busca, importação repetida | pytest + Postgres no CI |
| Migrações | subir, descer, subir de novo e `alembic check` | CI |
| Falhas | banco fora do ar, lento ou com esquema antigo: o dia é publicado | pytest |
| Aceitação | um teste por critério da spec, com o id no nome | pytest |
| Segurança | nenhum segredo nos registros nem nos logs; secrets só nos passos previstos | pytest (`test_workflows.py`) |

## Ordem de entrega

1. **Base**: ADR 0008, esquema, migrações, funções do banco e CI com Postgres.
2. **Gravar** (H1), confirmar a publicação e importar os dias ainda publicados (H2).
3. **Não repetir cards** (H4).
4. **Backup e alertas**.
5. **Custo, fontes e consultas** (H3, H7).
6. **Reprocessar** (H5) e **avaliar qualidade** (H6).

## Rastreabilidade

| Requisito | Módulo / componente |
|---|---|
| RF-201, RF-206, RF-207 | `runs`, `run_results`, `source_failures`; `pipeline.py`, `sources/collect.py` (motivo e tentativas) |
| RF-202, RF-203 | `items`, `item_contents`, `observations`; `domain/decisions.py` |
| RF-204 | `summaries`; `SummaryBatch` passa a trazer cada tentativa e os tokens, inclusive quando o lote falha |
| RF-205 | `days`, `published_cards`, `publications` |
| RF-208, RF-213 | `history/queries.py` |
| RF-209 | `exclude_published` |
| RF-210 | `process_stage`, `reprocess`, `republish_run` |
| RF-211 | `site_import.py` |
| RF-212 | `card_reviews` |
| RF-214 | `history export` (JSONL) e `pg_dump` |
| RNF-201 a RNF-203 | Neon Free, alerta de cota, medição semanal |
| RNF-204 a RNF-206 | banco privado, permissões mínimas, backup criptografado |
| RNF-207 | `NullHistoryStore`, limites de tempo, testes de falha |
| RNF-208, RNF-210 | `purge_expired`, permissões por função |
| RNF-209 | Alembic |
| RNF-211 | porta `HistoryStore` |

## Riscos

| Risco | Mitigação |
|---|---|
| Neon muda o plano gratuito | Postgres padrão: restaurar o backup em outro fornecedor e trocar o endereço |
| Volume acima do estimado | Alerta aos 80%; reduzir `raw_retention_days` ou passar ao plano pago |
| Tirar repetidos deixa um grupo abaixo do mínimo | Simular com os dias já publicados antes de ligar; a janela é configurável |
| Lote do LLM cancelado sem custo conhecido | Ler o uso dos itens concluídos; se não der, gravar custo nulo e mostrar a contagem no total do mês |
| Perda da chave privada do backup | Cópia no gerenciador de senhas; teste de abertura documentado |

## Histórico

| Data | Mudança | Motivo |
|---|---|---|
| 2026-11-22 | Criação: arquivos em repositório privado | Spec 003 aprovada |
| 2026-12-03 | Refeito com Postgres gerenciado; volume e repetição medidos com dados reais | O autor pediu nível profissional com o menor gasto possível |
| 2026-12-03 | Fase 2: `history provision`, `confirm` e `import-site` no job `confirm` | Ativação em um comando e recuperação de dias perdidos |
