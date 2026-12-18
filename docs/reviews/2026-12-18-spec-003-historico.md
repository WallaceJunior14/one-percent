# Code Review — Spec 003 (histórico das publicações)

- **Data**: 2026-12-18
- **Escopo**: todo o código da spec 003: `pipeline/src/one_percent/history/` (inclui migrações e `roles.sql`), `pipeline.py`, `cli.py`, `reprocess.py`, `republish.py`, `domain/published.py`, `summarizer/`; testes em `pipeline/tests/integration/history/`, `tests/integration/test_failed_run_history.py`, `tests/unit/test_workflows.py`; workflows `daily-content`, `db-migrate`, `db-backup`, `db-purge` e `ci`. Task T390 do `tasks.md`.
- **Spec relacionada**: `specs/003-historico-de-publicacoes/{spec,plan,tasks}.md`
- **Método**: leitura do código e dos testes. Nenhum teste, workflow ou comando contra o banco foi executado (revisão só de leitura). Os achados vêm da leitura e foram conferidos contra o código citado.
- **Veredito**: Aprovado com ressalvas (1 Alto precisa ser corrigido antes de fechar a T390)

## Resumo

A base está sólida: gravação do resultado numa única transação com inserções em lote, idempotência por `external_id`, dia guardado como texto idêntico ao publicado, permissões mínimas por função (testadas), retenção só pelo dono via `SECURITY DEFINER`, segredos fora de logs e erros (com teste de "canário"), segredos dos workflows limitados aos passos que os usam e uma bateria de testes contra Postgres real. A divisão em `collect_stage`, `select_stage` e `summarize_stage` ficou limpa e o reprocessamento reaproveita as mesmas etapas, sem duplicar a lógica.

Os problemas estão nas bordas onde o histórico encontra a operação:

- **Alto (CR-001)**: um endereço do banco malformado derruba o dia antes da coleta, porque o alerta de orçamento cria o store fora do `GuardedHistoryStore`. Quebra o RNF-207.
- A confirmação pelo hash (H1-7) devolve "já confirmado" quando o Pages ainda serve o dia anterior, sem esperar (CR-002); o teste usa um conteúdo desconhecido, que não é o caso real.
- Os limites de tempo do RNF-207 valem por comando SQL, não pela operação inteira (CR-003), e o teste usa relógio falso.
- Há divergência entre consultas duplicadas: o alerta de fonte com falha ignora reprocessamentos, e a consulta `history sources` não (CR-004). A busca lista como descartado um item que virou card em outra tentativa (CR-008).
- Parte do que o RF-206 pede ("alertas") nunca chega ao relatório gravado (CR-006).

| Severidade | Qtd |
|---|---|
| Crítico | 0 |
| Alto | 1 |
| Médio | 7 |
| Baixo | 11 |
| Pergunta | 3 |

## Status das correções (rodada 1, 2026-12-18)

Aplicadas em TDD (teste que reproduz, correção, verificação). Sem migração nova. Suíte completa: 534 testes passando; `ruff check`, `ruff format --check` e `mypy` limpos. Falta o re-review só do diff das correções.

| ID | Status | O que foi feito / motivo |
|---|---|---|
| CR-001 | Corrigido | `make_month_projection` cria o store só dentro do `project` (sob o `try` do alerta); `run_pipeline` isola `begin_run` e `read_previous_days`. Testes: `test_cli_resilience.py` (3 endereços inválidos pelo `cli.main`), `test_failed_run_history.py` |
| CR-002 | Corrigido | Com dia pendente, `already_confirmed` não encerra a espera; só `confirmed` (ou timeout). Teste com o Pages servindo o dia confirmado de ontem antes do novo |
| CR-003 | Corrigido | `tcp_user_timeout` e `keepalives_*` em `connect_args`; `GuardedHistoryStore` roda cada operação numa thread daemon e a abandona no prazo restante. Teste com operação travada. Não testado contra um servidor TCP real que aceita e não responde |
| CR-004 | Corrigido | `failed_sources_by_collected_day` em `queries.py` é a definição única, usada por `alerts` e `history sources`. Teste com reprocessamento no meio da sequência |
| CR-005 | Corrigido | `run_dates` vem de `run_results` (mesma base de `days_with_runs`). Teste com `begin_run` de hoje antes da projeção |
| CR-006 | Parcial | Alerta de orçamento (`SummaryBatch.alerts`) e falha do guard no `begin_run` agora entram em `run_results.alerts`. O alerta de cota (job `confirm`) segue só como anotação: **pendente de decisão** (decisão 4) |
| CR-007 | Pendente de decisão | Muda o contrato (campo no JSON) ou a operação (proibir `fake` no site real) |
| CR-008 | Corrigido | `_ITEMS` ignora reprocessamentos e itens que viraram card em outra tentativa do mesmo dia. Testes: tentativa repetida e reprocessamento |
| CR-009 | Corrigido | `record_review` recusa card de dia sem confirmação; `_RATES` exige `publications` |
| CR-010 | Corrigido | Falha antes da seleção grava `cost_usd = 0.0`. Falha durante o lote sem uso lido continua `None` (custo realmente desconhecido) |
| CR-011 | Corrigido | `pipeline_version()` usa `one_percent.__version__` |
| CR-012 | Corrigido | Falha de preparação (`load_config`, fontes, summarizer) grava a execução como `failed` e relança |
| CR-013 | Corrigido | `has_pending_days` só conta execuções `generated` |
| CR-014 | Corrigido | `HistorySchemaError`/`SettingsError` mostram a mensagem; o resto, só o tipo; sem "veja os logs" |
| CR-015 | Não corrigido | Refatoração ampla (constantes, leitura da URL, `emit_warning`), sem bug associado; fora desta rodada |
| CR-016 | Corrigido | `_prune_quietly`: falha na poda vira log, o dia segue |
| CR-017 | Não corrigido | Exige migração nova (0004) para apagar `items` órfãs, ou ajuste do plan; fica para decisão do autor |
| CR-018 | Não corrigido (parcial) | Os testes novos cobrem os casos reais de CR-002, CR-003 e CR-005 e executam os trechos `run:` no bash; as demais fragilidades (asserções de texto, atributos privados, contrato de `published_since`) seguem |
| CR-019 | Corrigido | Teste compara os bytes publicados com `days.content`; `republish_day` avisa se a ida e volta mudar o texto |
| CR-020 | Pendente de decisão | Depende de rodar o `db-backup` uma vez (T342) |
| CR-021 | Pendente de decisão | Risco aceito no plan; decisão do autor |
| CR-022 | Pendente de decisão | Decisão do autor e registro na spec |

## Aderência à spec 003

| Critério | Situação | Observação |
|---|---|---|
| H1-1 registro completo | OK | Itens, decisões, resumos, cards, relatório; `test_stores_complete_run` |
| H1-2 execução que não publica | Parcial | `failed`, `not_published`, `invalid_settings` gravados; falha antes do `begin_run` (chave do LLM, `load_config`, fontes) não deixa registro (CR-012) |
| H1-3 pulada | OK | `finish_run` com `skipped` |
| H1-4 resposta original, motivo e texto final | OK | `raw_response`, `errors`, `shortened_fields`, `final_text` |
| H1-5 mesma identidade entre dias | OK | `items.card_id` único; `same_item_on_two_days_keeps_one_identity` |
| H1-6 execução repetida sem duplicar | OK com ressalva | Idempotente por `external_id`; as tentativas do workflow são execuções distintas (ver CR-022) |
| H1-7 "publicado" só depois do site servir | Parcial | O desenho é correto; a espera não funciona quando o site serve o dia anterior (CR-002) |
| H2-1/H2-2 dia além de 7 dias | OK | `days.content` como texto; `returns_day_removed_from_public_site` |
| H2-3 importar dias publicados | OK com ressalva | Também importa dias de execuções `--fake` (CR-007) |
| H2-4 execução, contrato e parâmetros do dia | OK | Versão do pipeline sai como `unknown+<sha>` em produção (CR-011) |
| H3-1 custo do mês | OK | `history cost`; soma tudo, custo nulo contado à parte |
| H3-2 alerta com acumulado | Parcial | Conta errado o dia da execução em andamento (CR-005) |
| H3-3 fontes que falharam | Parcial | `history sources` OK; o alerta de 3 falhas seguidas ignora a regra de reprocessamento (CR-004) |
| H3-4 resumo da operação | Parcial | Alertas guardados são só o da comparação (CR-006) |
| H4-1 a H4-5 não repetir | OK | `exclude_published` por URL, `card_id` e título; janela 0; falha do banco vira alerta. Depende da confirmação (CR-002) |
| H5-1 a H5-5 reprocessar | OK | Data de referência original, `origin_run_id`, custo no mês, conteúdo como dado. Republicar só o dia atual |
| H6-1 a H6-3 qualidade | OK com ressalva | Aceita avaliar versão nunca publicada (CR-009) |
| H7-1/H7-2 busca | Parcial | Tentativas anteriores e reprocessamentos aparecem como descartes (CR-008) |
| RF-206 relatório com alertas | Parcial | Ver CR-006 |
| RNF-202 cota no relatório | Parcial | O alerta de cota sai como aviso no Actions, não no relatório gravado (CR-006) |
| RNF-205 segredos | OK | Só o tipo do erro é registrado; teste com senha de canário |
| RNF-207 publicação primeiro | Parcial | CR-001 e CR-003 |
| RNF-208 retenção | OK com ressalva | `items` nunca é apagada (CR-017) |
| RNF-210 integridade | OK | Escritor sem UPDATE, DELETE nem DDL; `purge_expired` só do dono |
| RNF-211 testabilidade | OK | `InMemoryHistoryStore` e `NullHistoryStore` |

## Achados

### Alto

#### CR-001 — Um `HISTORY_DATABASE_URL` malformado impede a publicação do dia
- **Onde**: `pipeline/src/one_percent/cli.py:62-87` (`make_summarizer` → `make_month_projection`) e `cli.py:340`
- **O que acontece**: `make_history_store` cria o `PostgresHistoryStore` dentro de uma `lambda`, e o `GuardedHistoryStore` captura qualquer erro. Mas `make_month_projection` faz `PostgresHistoryStore(url, ...)` na hora, sem proteção, e `PostgresHistoryStore.__init__` chama `create_history_engine`, que faz `make_url(url)` e `create_engine(...)`. Um secret com erro de digitação (`ArgumentError`) ou com esquema de outro driver (`NoSuchModuleError`) levanta aqui. A exceção não está em `HANDLED_FAILURES`, então `main` termina com traceback antes da coleta. O código de saída é 1, o workflow tenta de novo, falha de novo, e o dia não é publicado.
- **Por que importa**: o RNF-207 diz que uma falha do histórico "nunca impede" a publicação. O desenho trata o banco fora do ar com 3 tentativas e alerta, mas deixa sem proteção o caso mais simples de configuração errada. Nenhum teste de `test_history_failures.py` passa pelo `cli.main` com um endereço inválido.
- **Como corrigir**: criar o store da projeção de forma preguiçosa, dentro do `project`, que já está sob o `try/except` de `_month_projection`; ou capturar tudo em `make_month_projection` e devolver `None`. Acrescentar o teste "endereço inválido ainda publica", pelo `cli.main`. Em defesa em profundidade, `run_pipeline` também poderia isolar `begin_run` e `read_previous_days` com `try/except`, em vez de depender de o chamador sempre entregar um store protegido (hoje `begin_run` está fora do `try`, `pipeline.py:285`).

### Médio

#### CR-002 — `confirm_latest` não espera quando o Pages ainda serve o dia anterior
- **Onde**: `history/confirm.py:92-107` (laço de `confirm_latest`) e `confirm.py:50`
- **O que acontece**: o laço só continua esperando se `confirm_hash` devolve `unknown`. Logo depois do `git push` para o gh-pages, o site normalmente ainda serve o `latest.json` de ontem. O hash de ontem existe no banco e já está confirmado, então `confirm_hash` devolve `already_confirmed`, `found != "unknown"` é verdadeiro e a função retorna na hora, sem esperar e sem confirmar o dia de hoje.
- **Efeito**: o dia só é confirmado por um disparo posterior no mesmo dia (os crons de reserva ou o agendador externo, se existirem) ou, no pior caso, pelo `import-site` do dia seguinte. Esse `import-site` roda no job `confirm`, depois do job `generate`. Então o `exclude_published` do dia seguinte não vê os cards de ontem (só contam dias confirmados), e a H4 falha justamente no caso de maior valor, "ontem". É o mesmo risco que a T333 (marco de 3 dias sem repetição) vai medir.
- **Teste que não cobre**: `test_waits_for_pages_to_serve_the_new_day` usa `b"antigo"`, conteúdo que o banco não conhece. O caso real é o conteúdo conhecido e já confirmado.
- **Como corrigir**: quando `wait` for verdadeiro (há dia pendente recente), tratar `already_confirmed` como "ainda é o dia antigo" e continuar esperando; só encerrar quando o hash servido for de um dia pendente ou no timeout. Teste: o site serve primeiro o dia confirmado de ontem e depois o novo.

#### CR-003 — O limite de 60 s do RNF-207 não vale para a operação inteira
- **Onde**: `history/database.py:43-47`, `history/guard.py:64-84`, `tests/integration/history/test_history_failures.py` (`test_publishes_when_database_is_slow`)
- **O que acontece**: `statement_timeout`, `lock_timeout` e `idle_in_transaction_session_timeout` valem por comando, no servidor. `finish_run` envia cerca de 10 a 15 comandos numa transação, cada um com até o `remaining` inteiro. Não há limite de tempo no lado do cliente: sem `tcp_user_timeout` nem keepalives, uma conexão cujos pacotes são descartados depois de estabelecida bloqueia até o timeout do kernel (minutos), e o `statement_timeout` do servidor não ajuda se o servidor não responde. `begin_run` roda antes da coleta e `finish_run` antes de o job terminar. Uma travada longa consome o `timeout-minutes: 75` do job `generate`, que então falha sem publicar.
- **Teste**: `SlowStore` avança um relógio falso por `min(50, limite)`; prova a aritmética das tentativas, não o comportamento de um banco lento.
- **Como corrigir**: definir `tcp_user_timeout` (ou `keepalives_*`) em `connect_args` e, de preferência, um prazo real por operação (executar a operação numa thread com `join(timeout)`, ou com `signal.alarm` no Linux do CI). Testar com `pg_sleep` contra o Postgres local ou com um servidor TCP que aceita e não responde.

#### CR-004 — O alerta de "3 falhas seguidas" conta reprocessamentos; `history sources` não
- **Onde**: `history/alerts.py:16-35` (`_FAILING_SOURCES`) contra `history/queries.py:70-79` (`_COLLECTED_DAYS`)
- **O que acontece**: `_COLLECTED_DAYS` filtra `r.origin_run_id is null`; `_FAILING_SOURCES` não. Um reprocessamento tem a mesma `content_date`, status `generated`, `started_at` mais novo e nenhuma linha em `source_failures`. Com o `distinct on (content_date)`, ele vira o "último registro do dia" e apaga a falha daquele dia da sequência, então o alerta some. É o comportamento que a T360 corrigiu em `history sources` e `ops`, mas não em `alerts`.
- **Duplicação**: a regra "último registro de cada dia coletado" está escrita duas vezes, uma em SQL e uma em Python (`_streak`), e já divergiu. Os testes de `alerts` e de `sources` não se cruzam.
- **Como corrigir**: uma única definição (por exemplo, `collected_day_runs(connection, since)` em `queries.py`) usada pelos dois; e um teste em `test_alerts.py` com um reprocessamento no meio da sequência.

#### CR-005 — A projeção do mês conta o dia de hoje errado quando a execução já começou
- **Onde**: `history/budget.py:18-37` e `budget.py:109`
- **O que acontece**: `projected_month_usd` soma 1 dia quando `today not in month.run_dates`. Só que `run_dates` vem de `runs` (inclui a execução que já fez `begin_run`), e `days_with_runs` vem de `runs` ligado a `run_results` (só terminadas). Quando o alerta roda (dentro do `summarize`, depois do `begin_run`), a primeira execução do dia já está em `run_dates` e fora de `days_with_runs`. O resultado: o dia de hoje não é somado em lugar nenhum, e o custo de hoje é dividido por um dia a menos. A projeção sai maior (por exemplo, 3 dias em vez de 4 numa conta de 4 dias).
- **Teste que não cobre**: `test_projection_includes_the_run_still_being_recorded` não chama `begin_run` para hoje, então não reproduz a ordem real. `test_alert_projection_reads_the_accumulated_month` idem.
- **Como corrigir**: definir `run_dates` a partir de `run_results` (mesma base de `days_with_runs`), e escrever o teste com `begin_run` antes da projeção.

#### CR-006 — Os alertas gravados no relatório são só o da comparação
- **Onde**: `pipeline.py:233-246`, `pipeline.py:357`, `summarizer/anthropic.py:147-165`, `history/guard.py:35-38`
- **O que acontece**: `RunOutcome.alerts` só recebe `COMPARISON_UNAVAILABLE`. O alerta de orçamento (`check_budget`) é só log e anotação do Actions; o de cota roda no job `confirm` e também só vira anotação; o "histórico indisponível" do guard não chega ao relatório.
- **Contra a spec**: RF-206 lista "alertas" no relatório; H3-4 pede "alertas" por dia em `history ops`; RNF-202 pede que o relatório mostre o uso da cota; RNF-207 diz que a falha "entra no relatório e gera alerta". Hoje `ops` nunca mostra mais de 1 alerta por dia.
- **Como corrigir**: levar os alertas da execução (orçamento, e a falha do guard no `begin_run`, se o `finish_run` conseguir gravar) para `RunOutcome.alerts`. O de cota pode ficar no `confirm`, mas então é preciso decidir (e registrar na spec) que o RNF-202 se cumpre por anotação, não pelo relatório.

#### CR-007 — O `import-site` importa para o histórico o dia publicado por uma execução `--fake`
- **Onde**: `.github/workflows/daily-content.yml` (job `confirm`, `if: ${{ !inputs.fake }}`), `history/site_import.py:55-96`
- **O que acontece**: uma execução `workflow_dispatch` com `fake` publica resumos falsos no gh-pages e não grava nada (`NullHistoryStore`); o job `confirm` dela é pulado. Na execução seguinte, o `import-site` encontra `daily/<data>.json` com um hash que o banco não conhece e o grava como dia publicado e confirmado (`imported_from_site`). O conteúdo falso entra no histórico permanente, passa a valer para `published_day` (a versão confirmada mais recente) e para o `exclude_published`. Os dados `fake` não têm retenção.
- **Como corrigir**: marcar o conteúdo falso de forma que o importador reconheça (por exemplo, um campo opcional no JSON, ou não publicar `fake` em `daily/`); ou, no mínimo, documentar que `fake` só é seguro em dia sem publicação e proibir a execução `fake` sobre o site real. Decisão sobre o desenho: ver "Decisões pendentes".

#### CR-008 — A busca lista como descartado um item que virou card em outra execução do mesmo dia
- **Onde**: `history/search.py:43-60` (`_ITEMS`)
- **O que acontece**: `_ITEMS` pega toda observação com `decision <> 'card'` de qualquer execução, sem filtrar `origin_run_id is null` nem o estado da execução. Dois casos reais: (1) a primeira tentativa do workflow falhou ou não publicou (`no_summary` para todos os ranqueados) e a segunda publicou; (2) um reprocessamento rebaixa um item. Nos dois, o mesmo item aparece como `card` e como `no_summary`/`below_rank`. O `SELECT DISTINCT` não junta decisões diferentes. O docstring "O item que virou card aparece só como card" não vale nesses casos. Os testes de busca (`test_finds_cards_and_collected_items`) rodam uma execução só.
- **Como corrigir**: limitar `_ITEMS` à execução que descreve o dia (a mesma regra de `_DAY_RUNS`: última execução coletada, sem reprocessamentos) ou excluir itens que tenham `card` publicado no mesmo dia. Teste com tentativa repetida e reprocessamento.

### Baixo

#### CR-009 — Avaliar um card nunca publicado entra na taxa de imprecisão
- **Onde**: `history/reviews.py:60-70` (`_CARD`, `_RATES`), `reviews.py:106-125`
- **O que acontece**: `sample_cards` só olha dias confirmados, mas `record_review` aceita o id de qualquer `published_cards` (inclusive um rascunho de reprocessamento) e `_RATES` não exige `publications`. Uma avaliação de rascunho polui a meta de "1 impreciso em 10" por semana e por modelo (H6).
- **Como corrigir**: exigir `publications` em `_CARD` (ou marcar o rascunho no relatório) e em `_RATES`.

#### CR-010 — Falha antes do LLM grava custo nulo, que o `history cost` conta como "desconhecido"
- **Onde**: `pipeline.py:363-398` (`failed_outcome`), `history/budget.py`
- **O que acontece**: sem `result` e sem `usage`, o custo vai como `None` ("desconhecido"). Uma falha em `select_stage` ou um `APIStatusError` ao criar o lote (nenhum token gasto) vira "execução com custo desconhecido" e polui o aviso do `history cost`. Custo zero conhecido (nada foi chamado) deveria ser `0.0`, como já é nas execuções puladas e com configuração inválida.
- **Como corrigir**: `cost_usd=0.0` quando o erro ocorre antes de `summarizer.summarize` ter começado a lote; `None` só quando o lote existe e o uso não foi lido.

#### CR-011 — `pipeline_version` vira `unknown+<sha>` no workflow
- **Onde**: `cli.py:111-117`
- **O que acontece**: o workflow instala só o `requirements.lock` e roda com `PYTHONPATH=src`; o pacote não está instalado, então `importlib.metadata.version("one-percent-pipeline")` falha e a base é `unknown`. O sha ajuda, mas o RF-207 fica com um campo pouco legível. Localmente sai `0.1.0`.
- **Como corrigir**: ler a versão do `pyproject.toml` ou de uma constante em `one_percent/__init__.py` (a fonte única).

#### CR-012 — Falha antes do `begin_run` não deixa registro
- **Onde**: `cli.py:331-345`
- **O que acontece**: `load_config()`, `build_sources` e `make_summarizer` (inclusive `anthropic.Anthropic()` sem a chave) rodam antes de `run_pipeline`. Se falharem, não há `begin_run` nem `finish_run`: a execução não aparece nem como `interrupted`. O H1-2 pede registro de "falha do LLM".
- **Como corrigir**: chamar `history.begin_run(run)` logo depois de montar o `RunStart` e gravar `failed` num `except` amplo em `main`; ou levar a criação do summarizer para dentro do `try` do pipeline.

#### CR-013 — Um dia `not_published` conta como "pendente" e a confirmação espera 5 minutos à toa
- **Onde**: `history/confirm.py:59-70` (`has_pending_days`)
- **O que acontece**: `days` também é gravado para execuções `not_published` (abaixo do mínimo), que nunca chegam ao site. Por 3 horas, qualquer `confirm` seguinte acredita que há um dia a esperar e consome até 5 minutos. Combinado com o CR-002, o efeito prático hoje é pequeno; ao corrigir o CR-002, passa a pesar.
- **Como corrigir**: considerar pendentes só os dias cuja execução tem `status = 'generated'`.

#### CR-014 — A mensagem do comando `history` promete logs que não existem
- **Onde**: `history/cli.py:86-98`
- **O que acontece**: todo erro vira "o comando falhou (Tipo); veja os logs acima", mas nada foi logado antes (a exceção é engolida). Para o mantenedor, um `HistorySchemaError` ou um `OperationalError` fica sem causa visível. A intenção (RNF-205) é válida; o texto contradiz o código.
- **Como corrigir**: registrar, ao menos, a mensagem de `HistorySchemaError`/`SettingsError` (sem segredos, como o guard já faz) e trocar "veja os logs acima" por algo verdadeiro.

#### CR-015 — Duplicação entre módulos
- **Onde**: vários
- **O que acontece**:
  - `EXIT_*` definidos em `cli.py`, `history/cli.py` e `history/report_commands.py`.
  - `HISTORY_DATABASE_URL` lida em 5 lugares (`make_month_projection`, `make_history_store`, `run_reprocess`, `run_republish`, `run_history`), e `run_reprocess` e `run_republish` repetem a mesma abertura (URL, configurações, mensagem).
  - A anotação `::warning::` é emitida em `guard.emit_alert`, `anthropic.check_budget` e `alerts.format_warning`.
  - `history/cli.py:_import` importa `pipeline_version` de `one_percent.cli` dentro da função (dependência circular disfarçada: o pacote `history` depende do CLI).
- **Como corrigir**: um módulo pequeno (`one_percent/ops.py` ou `history/env.py`) com as constantes de saída, a leitura da URL e `emit_warning`; `pipeline_version` passa para ele.

#### CR-016 — Falha em `prune_old_days` depois de publicar grava a execução como `failed`, sem o dia
- **Onde**: `pipeline.py:297-305`
- **O que acontece**: `publish` já escreveu `latest.json` e `daily/`; se `prune_old_days` lançar `OSError`, o `except` grava `failed` (sem `day`) e relança, e o job termina com erro e não chega ao `publish` do gh-pages. O dia foi gerado mas não sobe, e o registro diz "falhou" sem o conteúdo.
- **Como corrigir**: isolar a poda (é limpeza, não deveria derrubar o dia) com `try/except` e log.

#### CR-017 — `items` nunca é apagada; "enquanto referenciado" não é cumprido
- **Onde**: `history/migrations/versions/0003_retention_and_previous_date.py` (`purge_expired`), plan "Modelo de dados"
- **O que acontece**: a função apaga observações, resumos e conteúdos vencidos, mas as linhas de `items` (identidade e URL) ficam para sempre, mesmo sem nada referenciando. O volume é pequeno (cerca de 1.000 linhas por dia), mas o plan promete "enquanto referenciado".
- **Como corrigir**: apagar `items` órfãs na mesma função (sem `item_contents`, `summaries` nem `published_cards`), ou ajustar o plan para "sem prazo".

#### CR-018 — Testes frágeis ou que provam menos do que o nome diz
- `test_publishes_when_database_is_slow` (CR-003): relógio falso, não banco lento.
- `test_workflows.py`: várias asserções são de texto (`"exit 1" in verify`, `"count(*)" in verify`, `"|| echo" in c`). Não detectariam uma comparação do `awk` errada ou removida. O workflow de backup não tem teste de conferência real da lógica de contagem.
- `test_failed_run_history.py`: lê `s._items` (atributo privado de `FakeSource`) e troca `one_percent.pipeline.publish` por uma função `*args`, que quebra se a chamada passar a usar argumentos nomeados.
- `test_published_since.py`: `len(found) >= 15` é um limite fraco; importa `_sources_at` (privado) de `published.py`.
- `test_alerts.py` importa `DEAD_URL` e `PASSWORD` de outro módulo de teste.
- `test_database.py` exige exatamente o Postgres 18; é intencional, mas a falha em quem tiver outra versão local não diz isso na mensagem.
- `test_store_contract.py`: a "bateria comum" não cobre `published_since`, que na versão em memória tem outra semântica; o contrato real do H4 só é testado no Postgres.
- Não há teste de `exclude_published` combinado com um reprocessamento de dia passado, nem de reprocessamento que falha (a execução deveria ficar `failed`).

#### CR-019 — A republicação reescreve o JSON em vez de gravar o texto guardado, e o teste não compara
- **Onde**: `republish.py:27-31`, `tests/integration/history/test_republish.py`
- **O que acontece**: `republish_day` faz `json.loads` e `publish` regrava com `render_day`. O hash só bate com `days.content_hash` (e a confirmação só acontece) se a ida e volta for idêntica byte a byte. Hoje é (mesma ordem de chaves, mesmos separadores, floats com `repr` estável), mas nada garante. O teste `test_publishes_the_stored_version_of_the_current_day` confere a data e `daily == latest`, e não que os bytes publicados são os de `days.content`.
- **Como corrigir**: gravar o texto guardado (já validado com `validate_daily_content`), ou acrescentar ao teste a igualdade com `days.content` e a confirmação do hash depois.

### Perguntas

#### CR-020 — O `pg_dump` com `history_reader` funciona sem permissão nas sequências?
`0002_grant_role_permissions.py` concede `SELECT ON ALL TABLES`, que não inclui sequências, e as colunas `Identity` criam sequências. Dependendo da versão do servidor e do `pg_dump`, ler o estado de uma sequência exige `SELECT` ou `USAGE` nela, e a falta pode derrubar o dump (ou deixar os valores das sequências fora da cópia). Nenhum teste roda `pg_dump` com `history_reader`, e a T342 (abrir um backup real) ainda está pendente. Não consegui confirmar o comportamento só pela leitura. Sugestão: rodar o `db-backup` uma vez manualmente antes de dar o backup como pronto; se falhar, `GRANT SELECT ON ALL SEQUENCES` para `history_reader` na próxima migração (e `ALTER DEFAULT PRIVILEGES ... ON SEQUENCES`).

#### CR-021 — Artefato do backup em repositório público e o RNF-206
O RNF-206 diz que o histórico é privado e "não é republicado em lugar nenhum". O backup criptografado com `age` fica como artefato do Actions do repositório público (90 dias), baixável por quem tem conta no GitHub. O plan aceita isso explicitamente (só abre com a chave privada). Confirma que o risco aceito vale também para o futuro (vazamento da chave privada, ou criptografia quebrada daqui a anos expõe 90 dias de cópias), ou o backup deve ir para um destino privado?

#### CR-022 — As 2 tentativas do workflow devem contar como a "mesma execução"?
`new_external_id` gera um id novo por processo, de propósito. A segunda tentativa do mesmo disparo (depois de um `not_published` ou de uma falha temporária) cria outra execução, outro `days` e, se a primeira publicou rascunho, outro conjunto de observações. Isso é coerente com o custo real (cada tentativa chama o LLM e entra em `history cost`), mas o H1-6 diz que uma execução "repetida ou retomada" não cria registros duplicados da mesma execução. Está certo tratar a tentativa como outra execução? Se sim, vale registrar na spec; os CR-004 e CR-008 mostram que essa escolha afeta as consultas.

## Decisões pendentes

1. **Como marcar conteúdo `fake` (CR-007)**: proibir execução `fake` no site real, marcar o JSON, ou aceitar o risco e documentar. Muda o contrato (campo opcional) ou a operação; decisão do autor.
2. **Backup em artefato público (CR-021)**: manter ou mudar de destino.
3. **Tentativas repetidas como execuções distintas (CR-022)**: confirmar e escrever na spec.
4. **Alertas no relatório (CR-006)**: decidir se o aviso de cota deve ir para `run_results.alerts` (mudança de desenho) ou se a spec passa a dizer que a cota é avisada só como anotação.

## Pontos fortes (para não regredirem)

- Gravação do resultado numa única transação, com `ON CONFLICT DO NOTHING` e `sort_by_parameter_order` para ligar cada resumo ao seu item, e teste de que o número de comandos não cresce com o número de resumos.
- `days.content` como texto, com o hash do mesmo texto, e `test_stored_day_is_identical_to_published_file`.
- Compatibilidade com a revisão anterior (`LEGACY_REVISIONS`) para migração em duas fases.
- Permissões: escritor sem UPDATE/DELETE/DDL, `alembic_version` só do dono, `purge_expired` com `SET search_path` e `REVOKE ... FROM PUBLIC`. Testes cobrem cada negação.
- Os segredos dos workflows ficam em passos específicos, com testes; o valor de `republish_run` chega ao shell só como variável.
- `exclude_published` usa a tokenização e o limiar da deduplicação (uma regra de semelhança só) e deixa o dia de hoje de fora.

## Próximos passos sugeridos

1. Corrigir o CR-001 com teste; depois CR-002, CR-003 e CR-004 (afetam diretamente o "histórico nunca bloqueia" e a H4).
2. Responder às Perguntas CR-020 a CR-022; rodar o `db-backup` uma vez (T342) antes de dar a Fase 4 como entregue.
3. Rodar `dev-review-fix` e um re-review só do diff das correções (rodada 1).
