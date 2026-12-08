# Tasks 003 — Histórico das publicações capturadas

Spec: [spec.md](./spec.md) · Plan: [plan.md](./plan.md)

Cada task segue Red → Green → Refactor: o teste indicado é escrito primeiro e precisa falhar antes da implementação.

Legenda: `[ ]` pendente · `[x]` feita · `[P]` pode ser feita em paralelo · **[Autor]** depende de conta ou credencial do autor

Até a T317, tudo roda com o Postgres local. O workflow diário só muda de comportamento quando a credencial do banco for cadastrada.

## Fase 0 — Base do banco

- [x] T300 ADR 0008: histórico em Postgres gerenciado (alternativas, custo, permissões, backup)
  - Teste: —
  - Cobre: RNF-201
- [x] T301 Dependências (SQLAlchemy, psycopg, Alembic) no `pyproject.toml` e no lock com hashes; `compose.yaml` com Postgres local; Postgres no CI
  - Teste: `integration/history/test_database.py` — `connects_to_test_database`
  - Cobre: RNF-211
- [x] T302 Esquema do plan em `schema.py` e primeira migração
  - Teste: `test_migrations.py` — `upgrades_downgrades_and_upgrades_again`, `schema_matches_migrations`
  - Cobre: RNF-209
- [x] T303 Funções `history_owner`, `history_writer` e `history_reader`, com permissões mínimas
  - Teste: `test_permissions.py` — `writer_cannot_update_or_delete`, `reader_cannot_insert`
  - Cobre: RNF-210
- [x] T304 [P] Seção `history:` e `projection_min_days` no `pipeline.yaml`
  - Teste: `test_pipeline_settings.py` — `loads_history_defaults`, `rejects_negative_repeat_window`
  - Cobre: RNF-208 (prazo configurável), RF-209 (janela configurável)

## Fase 1 — Gravar cada execução (H1)

- [x] T310 Porta `HistoryStore`, `NullHistoryStore` e versão em memória, com uma bateria de testes comum à versão Postgres
  - Teste: `test_store_contract.py` — `starting_same_run_twice_creates_one_run`, `run_without_result_is_reported_as_interrupted`
  - Cobre: RF-201, H1-6, RNF-211
- [x] T311 Dividir `run_pipeline` em `collect_stage` e `process_stage`, sem mudar o resultado publicado
  - Teste: `test_pipeline_e2e.py` atual continua verde; `process_stage_runs_from_given_items`
  - Cobre: base da H5
- [x] T312 Decisão e motivo de cada item em todas as etapas; `dedupe` devolve os grupos
  - Teste: `test_decisions.py` — `every_collected_item_has_exactly_one_decision`, `duplicate_points_to_kept_item`
  - Cobre: H1-1, RF-202
- [x] T313 `SummaryBatch` com cada tentativa: resposta original, erros, encurtamentos e tokens. Lote cancelado informa o uso conhecido
  - Teste: `test_anthropic_summarizer.py` — `keeps_raw_response_of_invalid_summary`, `records_shortened_fields`, `timeout_reports_known_usage`
  - Cobre: H1-4, RF-204
- [x] T314 [P] `collect` devolve o motivo e as tentativas de cada fonte com falha
  - Teste: `test_collect.py` — `reports_reason_and_attempts_of_failed_source`
  - Cobre: RF-206
- [x] T315 `PostgresHistoryStore` grava o resultado em uma transação: itens únicos por conteúdo, decisões, resumos, dia como texto, cards e parâmetros
  - Teste: `test_postgres_store.py` — `stores_complete_run`, `same_item_on_two_days_keeps_one_identity`, `stored_day_is_identical_to_published_file`, `rolls_back_partial_result`
  - Cobre: H1-1, H1-5, H2-1, H2-4, RF-203, RF-205, RF-207
- [x] T316 CLI grava todos os estados: gerada, não publicada, pulada, falhou (inclusive configuração inválida). `--fake` não grava
  - Teste: `test_cli.py` — `records_run_below_minimum`, `records_skipped_run`, `records_summarizer_failure`, `records_invalid_settings`, `fake_run_is_not_recorded`
  - Cobre: H1-2, H1-3, RF-201
- [x] T317 Falha isolada: limites de tempo, 3 tentativas e alerta. Nenhum segredo em registros, logs ou erros
  - Teste: `test_history_failures.py` — `publishes_when_database_is_down`, `publishes_when_database_is_slow`, `publishes_when_schema_is_outdated`, `never_exposes_secrets`
  - Cobre: RNF-204, RNF-205, RNF-207

## Fase 2 — Produção, confirmação e importação (H1, H2)

- [x] T320 Workflow `db-migrate.yml`, manual, no ambiente `production`
  - Teste: `test_workflows.py` — `migrations_require_production_environment`
  - Cobre: RNF-210
- [x] T321 `docs/ops/historico.md`: criar o banco, as funções e os secrets, passo a passo
  - Teste: seguido na T322 (o comando `history provision` automatiza as funções, as senhas e os secrets; testado com `gh` falso e Postgres local)
  - Cobre: RNF-205
- [x] T322 **[Autor]** Criar a conta e o projeto no Neon, rodar `history provision` (cadastra os secrets) e aprovar a primeira migração, seguindo `docs/ops/historico.md`
  - Pronto quando: `db-migrate` termina com sucesso
- [x] T323 `history confirm` e job `confirm` no workflow diário; secret do banco só nos passos que usam
  - Teste: `test_confirm.py` — `confirms_day_with_same_hash`, `does_not_confirm_unpublished_day`, `confirming_twice_changes_nothing`; `test_workflows.py` — `database_secret_is_scoped_to_steps`
  - Cobre: H1-7, RF-205
- [x] T324 `history import-site`: importa os dias ainda publicados
  - Teste: `test_site_import.py` — `imports_published_days`, `importing_twice_does_not_duplicate`, `skips_days_already_recorded`
  - Roda no job `confirm` de toda execução (recupera dias perdidos por falha do banco, RNF-207)
  - Cobre: H2-3, RF-211
- [x] T325 `history day`
  - Teste: `test_queries.py` — `returns_day_removed_from_public_site`
  - Cobre: H2-1, H2-2, RF-208
- [ ] T326 **Marco**: 3 dias de execuções gravadas e confirmadas em produção; volume medido e comparado com a estimativa do plan
  - Cobre: RNF-203

## Fase 3 — Não repetir cards (H4)

- [x] T330 `exclude_published`, por URL ou título original, considerando o grupo inteiro
  - Teste: `test_exclude_published.py` — `drops_same_url`, `drops_similar_original_title`, `drops_group_when_any_member_was_published`, `zero_window_disables_comparison`
  - Cobre: H4-1, H4-2, H4-3, RF-209
- [x] T331 Integrar depois do dedupe e antes do ranking, só com dias anteriores confirmados
  - Teste: `test_pipeline_e2e.py` — `fills_slots_with_other_candidates`, `rerun_of_same_day_keeps_its_cards`, `publishes_without_comparison_when_history_is_unavailable`, `minimum_rule_is_unchanged`
  - Cobre: H4-4, H4-5
- [x] T332 Simular com os dias gravados antes de ligar: cards que sobrariam por grupo em cada dia
  - Resultado (2026-12-04): hoje, 100 cards em vez de 105. Nos 7 dias anteriores, o pior foi o domingo 29/11, com pelo menos 37 cards inéditos e 14 no menor grupo (mínimos: 15 e 7)
  - Pronto quando: nenhum dia simulado cai abaixo do mínimo, ou a janela padrão é revista com o autor
- [ ] T333 **Marco**: 3 dias seguidos em produção sem card repetido

## Fase 4 — Backup, retenção e alertas

- [x] T340 `purge_expired` no banco e `history purge`
  - Incluir na mesma migração: data do card anterior em `observations` (H4-1; hoje só existe na memória da execução). O código precisa aceitar a revisão anterior até a migração ser aplicada
  - Teste: `test_retention.py` — `deletes_only_expired_raw_data`, `keeps_source_of_published_cards`, `rejects_retention_below_30_days`
  - Feito (2026-12-07): migração `0003` (`purge_expired` só para o dono, `observations.previous_date`), `history purge` e workflow manual `db-purge.yml` (ambiente `production`). O código aceita as revisões 0002 e 0003
  - Cobre: RNF-208, RNF-210
- [x] T341 Workflow `db-backup.yml`: dump, restauração num Postgres temporário, conferência, criptografia
  - Teste: `test_workflows.py` — `backup_is_verified_before_upload`, `backup_is_encrypted_before_upload`
  - Feito (2026-12-07): `provision` também cadastra `HISTORY_BACKUP_URL` (leitor); quem já provisionou roda `provision` de novo. Falta o secret `HISTORY_BACKUP_AGE_RECIPIENT` (T342)
  - Cobre: RNF-206
- [ ] T342 **[Autor]** Gerar a chave do backup, guardar a parte privada no gerenciador de senhas e abrir um backup real
- [x] T343 [P] Alertas de cota e de fonte com 3 falhas seguidas
  - Teste: `test_alerts.py` — `warns_at_quota_ratio`, `warns_after_three_consecutive_failures`
  - Cobre: RNF-202

## Fase 5 — Custo, fontes e busca (H3, H7)

- [x] T350 Custo do mês e projeção; o alerta de orçamento passa a usar o acumulado
  - Teste: `test_budget.py` — `sums_failed_and_repeated_runs`, `projects_remaining_days`, `falls_back_without_enough_history`, `counts_runs_with_unknown_cost`
  - Cobre: H3-1, H3-2
  - Feito (2026-12-07): `history cost`; o `run` passa a projetar o mês com o acumulado do histórico (`history/budget.py`), com a regra da spec 002 como reserva
- [x] T351 [P] `history sources` e `history ops`
  - Teste: `test_queries.py` — `counts_consecutive_source_failures`, `summarizes_operation_by_day`
  - Cobre: H3-3, H3-4, RF-206, RF-208
- [x] T352 [P] `history search`, com filtros
  - Teste: `test_search.py` — `finds_cards_and_collected_items`, `applies_each_filter`
  - Cobre: H7-1, H7-2, RF-213
  - Feito (2026-12-07): cards pelo índice GIN existente; itens coletados (`simple`) sem índice próprio, por falta de migração (ver relatório)
- [x] T353 [P] `history export` em JSONL
  - Teste: `test_export.py` — `exports_every_table_as_json_lines`
  - Cobre: RF-214

## Fase 6 — Reprocessar e avaliar (H5, H6)

- [x] T360 `reprocess RUN`: nova versão a partir dos itens guardados, com a data de referência original
  - Teste: `test_reprocess.py` — `does_not_call_sources`, `keeps_original_version`, `uses_original_reference_date`, `cost_counts_in_month`, `stored_items_are_sent_as_untrusted_content`
  - Cobre: H5-1, H5-4, H5-5, RF-210
  - Feito (2026-12-07): comando `reprocess RUN` (`external_id`); a nova execução guarda `origin_run_id`; `history sources` e `history ops` ignoram reprocessamentos; o custo entra no mês da data do dia reprocessado
- [x] T361 `history versions`: cards e custo lado a lado
  - Teste: `test_queries.py` — `compares_versions_of_a_day`
  - Cobre: H5-2, RF-208
- [x] T362 Entrada `republish_run` no workflow: só o dia atual, com validação e mínimo
  - Teste: `test_republish.py` — `rejects_past_day`, `applies_minimum_rule`, `does_not_call_the_llm`
  - Cobre: H5-3
  - Feito (2026-12-07): comando `republish RUN` e passo próprio no workflow (sem a chave da API); `workflow_dispatch` com `republish_run`
- [x] T363 `history sample` e `history review`; `docs/ops/medicao-mvp.md` passa a apontar para eles
  - Teste: `test_reviews.py` — `links_review_to_model`, `reports_rate_by_week_and_model`, `sample_is_varied_and_unreviewed`
  - Cobre: H6-1, H6-2, H6-3, RF-212
  - Feito (2026-12-07): sem migração: `history_writer` já tem INSERT em `card_reviews` (teste em `test_permissions.py`); o modelo vem do resumo do card, sem coluna nova

## Fase final — Qualidade

- [ ] T390 `dev-code-review` e correções com `dev-review-fix`
- [ ] T391 `dev-security`: credenciais, permissões do banco, workflows novos e backup
- [ ] T392 README, CHANGELOG e `.env.example` com `dev-docs`
- [ ] T393 (acompanhamento, não bloqueia o encerramento) Conferir "Como saber que funcionou" da spec após 30 dias

## Histórico

| Data | Mudança | Motivo |
|---|---|---|
| 2026-12-03 | Criação | Plan 003 aprovado |
| 2026-12-03 | Fase 2 implementada (T320, T321, T323 a T325); T322 ganhou o comando `history provision` | Reduz a ativação a um comando do autor |
| 2026-12-04 | Fase 3 implementada (T330 a T332) e T322 concluída; data do card repetido (H4-1) entra na migração da T340 | Evita uma migração em produção só para uma coluna |
| 2026-12-07 | Fase 4 implementada (T340, T341, T343); T342 documentada, falta o autor; `purge` em workflow manual próprio, `provision` cadastra o secret do leitor | Só o dono pode apagar; o backup precisa de uma credencial de leitura |
| 2026-12-07 | Fase 5 implementada (T350 a T353); alerta de orçamento usa o acumulado do mês | Custo real medido pelo histórico |
| 2026-12-07 | Fase 6 implementada (T360 a T363); `history review` grava com a credencial `history_writer` | Reprocessar e avaliar sem nova migração |
