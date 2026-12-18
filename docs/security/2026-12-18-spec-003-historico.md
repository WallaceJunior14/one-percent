# Auditoria de Segurança — spec 003 (histórico de publicações em Postgres/Neon)

- **Data**: 2026-12-18
- **Escopo**: `pipeline/src/one_percent/history/` (inclui `roles.sql`, `provision.py`, `database.py`, `postgres.py`, migrações 0001–0003), `republish.py`, `reprocess.py`, `cli.py`, os cinco workflows em `.github/workflows/` (`daily-content`, `db-migrate`, `db-backup`, `db-purge`, `ci`), `pipeline/pyproject.toml` e `requirements.lock`, `docs/ops/historico.md` e a spec/plan/tasks da 003.
- **Auditorias anteriores**: `2026-11-16-mvp.md` e `2026-11-24-spec002.md` (SEC-001 a SEC-008). Numeração continua em SEC-009.
- **Restrições da rodada**: sem ler `.env.local` nem `.neon`, sem `gh run/workflow`, sem disparar workflows, sem alterar código. Configurações que só existem no GitHub/Neon (regras do ambiente `production`, escopo dos secrets, proteção de branch) **não foram verificadas**; estão em "Decisões pendentes".
- **Ferramentas executadas**:
  - `pip-audit -r requirements.lock` (psycopg 3.3.9, sqlalchemy 2.1.9, alembic 1.20.1, certifi 2026.10.23, anthropic 2.9.0 e demais): **nenhuma vulnerabilidade conhecida**.
  - `git ls-remote` das 5 actions: os SHAs fixados em todos os workflows batem com as tags comentadas (`checkout v5`, `setup-python v6`, `upload-artifact v5`, `download-artifact v6`, `setup-node v5`).
  - `git grep` e `git log -G/-S` (121 commits, todos os branches) por `postgresql://usuário:senha@`, `npg_`, `*.neon.tech`, `sk-ant-api03-...`, `AGE-SECRET-KEY`, chave `age1...`: **nada real**; só exemplos de teste (`u:p@`, `owner:pw@`) e o placeholder do `.env.example`. `.env.local` e `.neon` estão ignorados (`git check-ignore`), nunca foram versionados (`git log --all -- .env.local .neon` vazio).
  - Sondas em Python (scratchpad, fora do projeto, com o venv do pipeline): (1) com `logging.basicConfig(INFO)`, como no `main()`, o SQLAlchemy **não** imprime SQL nem parâmetros; (2) `create_history_engine` entrega ao psycopg `sslmode=verify-full` + `sslrootcert` mesmo quando o endereço traz `?sslmode=disable` ou `?host=outro&sslmode=require`; só `localhost`/`127.0.0.1`/`::1` ficam sem TLS.
  - Não executados: `gitleaks`, `semgrep`, `bandit` (não instalados); a suíte de testes (fora do escopo).

**Rodada de correção 1 (2026-12-18)**: SEC-009, SEC-011 e SEC-013 corrigidos; SEC-014 e SEC-016 parciais; SEC-010, SEC-012, SEC-015 e SEC-017 não corrigidos (decisão do autor ou migração). Suíte completa passando, `ruff` e `mypy` limpos. Falta a conferência manual do ambiente `production` no GitHub (Decisões pendentes, item 1).

## Superfície de ataque

- **Ativos**: (1) credencial do **dono** do banco (`HISTORY_MIGRATION_URL`: DDL, DELETE, DROP); (2) credencial do **escritor** (`HISTORY_DATABASE_URL`: SELECT + INSERT, usada no job que processa conteúdo externo, ao lado da chave da Anthropic); (3) credencial do **leitor** (`HISTORY_BACKUP_URL`: SELECT); (4) o conteúdo do histórico e o backup `.age`, que fica em artefato de repositório **público** por 90 dias; (5) a integridade do `days.content`, que a republicação coloca no site.
- **Entradas**: `workflow_dispatch` (`fake`, `skip_if_published`, `republish_run`), texto das fontes externas que vira linha no banco e prompt do reprocessamento, JSON do site público lido pelo `import-site`, URLs de banco nos secrets.
- **Fronteiras de confiança**: quem tem escrita no repositório controla os workflows; o dono do banco só entra pelo ambiente `production` (aprovação do autor, só `main`); o job `generate` fica sem escrita no repo; as dependências são instaladas com `--require-hashes`.
- **Conclusão geral**: o desenho está sólido. Privilégio mínimo por papel testado em `test_permissions.py`, `permissions: {}` no topo de todos os workflows, escopo de secret por passo, actions e imagem do Postgres fixadas por SHA/digest, SQL 100% parametrizado, TLS verificado no engine, erros do banco só com o tipo da exceção, backup criptografado antes de virar artefato. Nenhum achado Crítico ou Alto. Os achados abaixo são de endurecimento.

## Resumo

| Severidade | Qtd |
|---|---|
| Crítico | 0 |
| Alto | 0 |
| Médio | 1 |
| Baixo | 4 |
| Info | 4 |

## Achados

### SEC-009 · [Médio] A proteção do ambiente `production` não é verificada quando ele já existe
- **Local**: `pipeline/src/one_percent/history/provision.py:497-502` (`_ensure_environment`) e `:471-474` (grava `HISTORY_MIGRATION_URL` no ambiente).
- **Categoria**: OWASP A05 (configuração insegura) / CWE-1188 / CICD-SEC-1 (controles de fluxo insuficientes)
- **Descrição**: se o ambiente `production` já existe, o `provision` retorna sem conferir revisores obrigatórios nem a política de branches ("as regras que o autor definiu ficam como estão") e grava mesmo assim o secret do **dono** do banco nele. Os workflows `db-migrate` e `db-purge` dependem disso: o `if: github.ref == 'refs/heads/main'` fica dentro do próprio workflow, e quem edita o workflow num branch remove essa linha. A única barreira real é a política do ambiente (revisor + só `main`). `docs/ops/historico.md` afirma que o comando deixa o ambiente "com você como revisor obrigatório, só o branch main", o que só é verdade quando o ambiente é criado pelo comando.
- **Cenário de exploração**: o ambiente `production` foi criado antes (por exemplo, para outro deploy) sem revisor ou sem restrição de branch. Um token do GitHub com escrita, uma conta comprometida ou uma dependência de dev maliciosa cria um branch com um workflow que declara `environment: production`, lê `secrets.HISTORY_MIGRATION_URL` e roda `DROP`/`DELETE` ou copia o conteúdo. O `purge_expired` e o "dono não é o escritor" deixam de proteger, porque o atacante já tem o dono.
- **Impacto**: perda ou adulteração de todo o histórico, e o `days.content` adulterado entra no site pela republicação. A prova de recuperação é o backup semanal, que também seria alvo se a chave `age` vazasse.
- **Correção recomendada**: no `provision`, quando o ambiente existe, consultar `gh api repos/{repo}/environments/production` e **falhar** (ou avisar com confirmação explícita) se `protection_rules` não tiver `required_reviewers` ou se `deployment_branch_policy` não restringir a `main`, antes de gravar o secret do dono. Conferir uma vez o estado atual em Settings > Environments > production (ver Decisões pendentes).
- **Teste sugerido**: em `test_provision.py`, `Gh` falso devolvendo 200 para o ambiente sem `required_reviewers` → `ProvisionError` e nenhum `secret set --env`; com revisor e política `main` → segue.
- **Status**: Corrigido (2026-12-18). `provision` confere, antes de tocar no banco ou gravar o secret do dono, que o ambiente existente exige revisor e limita o deploy só ao `main`; senão falha com `ProvisionError`. Testes com `gh` falso em `test_provision.py`; `docs/ops/historico.md` atualizado

### SEC-010 · [Baixo] Secrets do escritor e do leitor no nível do repositório; `db-backup` sem trava de branch
- **Local**: `.github/workflows/db-backup.yml:10,23-24,49` (`workflow_dispatch` sem `if: github.ref == 'refs/heads/main'`, sem `environment`); `daily-content.yml:88,115,191` (`HISTORY_DATABASE_URL`); `provision.py:469,475` (ambos gravados como secret de repositório).
- **Categoria**: CICD-SEC-2 (controle de acesso insuficiente) / CWE-522
- **Descrição**: ao contrário do dono, o escritor e o leitor ficam disponíveis a qualquer workflow que alguém com escrita crie num branch (por `push`, ou por `workflow_dispatch` num branch que o contenha). O `db-backup` ainda permite disparo manual a partir de qualquer branch, ao contrário de `db-migrate` e `db-purge`.
- **Cenário de exploração**: o mesmo pré-requisito do SEC-009 (escrita no repositório). Com o leitor, o atacante lê todas as tabelas (conteúdo público, mais `raw_response` do LLM e custos). Com o escritor, insere linhas falsas (`published_cards`, `items`) que fazem o dedup tratar notícias reais como já publicadas, ou grava um `days` que depois seria republicado por quem tiver acesso ao dispatch.
- **Impacto**: vazamento de dado operacional (baixa sensibilidade, RNF-204) e envenenamento do histórico; não dá para apagar nem alterar (testado). Limitado a quem já tem escrita; para um repositório de um autor só, a exposição é baixa.
- **Correção recomendada**: (1) em `db-backup`, adicionar `if: github.ref == 'refs/heads/main'` ao job (defesa extra, igual aos outros) e, se quiser, mover `HISTORY_BACKUP_URL` para um ambiente `backup` restrito a `main`; (2) manter o escritor no repositório (o cron precisa dele sem aprovação) e proteger o branch `main`/exigir 2FA e tokens de menor escopo para a conta; (3) rotacionar com `provision` (já troca as senhas) se um token com escrita vazar.
- **Teste sugerido**: teste de contrato que lê os YAML e exige `github.ref == 'refs/heads/main'` ou `environment:` em todo job que usa `secrets.HISTORY_*`, exceto o conjunto explícito do `daily-content`.
- **Status**: Pendente de decisão do autor (mover `HISTORY_BACKUP_URL` para ambiente `backup` e travar o `db-backup` em `main` muda a operação e os secrets)

### SEC-011 · [Baixo] A verificação do certificado só vale no engine Python; fora dele o TLS depende do endereço do secret
- **Local**: `.github/workflows/db-backup.yml:62-67,78-82` (`PGSSLMODE=verify-full` por variável de ambiente); `docs/ops/historico.md:154` (`pg_restore --dbname <endereço>`); `database.py:86-90` (isenta só hosts locais, correto).
- **Categoria**: OWASP A02 / CWE-295 (validação de certificado)
- **Descrição**: no libpq, um parâmetro do próprio endereço (`?sslmode=require`, o formato que o Neon copia na tela de conexão) **vence** `PGSSLMODE`. O `provision` hoje remove a query (`_parse` → `query={}`), então os três secrets saem sem `sslmode` e o backup verifica o certificado. Se alguém cadastrar `HISTORY_BACKUP_URL` à mão com `?sslmode=require`, o `pg_dump` cifra mas não valida o servidor, sem nenhum aviso, ao contrário do que o comentário do workflow garante. O mesmo vale para o `pg_restore` da documentação (sem `sslmode`, o padrão do libpq é `prefer`, que nem exige TLS).
- **Cenário de exploração**: atacante na rede do runner ou do autor (DNS/rota) apresenta certificado falso; captura a credencial do leitor e serve um dump adulterado, que ainda passaria na conferência de contagens se mantiver o número de linhas.
- **Impacto**: baixo (runners do GitHub, Neon exige TLS, e o `provision` produz endereços sem a query). É defesa em profundidade.
- **Correção recomendada**: no passo do backup, recusar o secret com `sslmode=`/`sslrootcert=` no endereço (`case "$HISTORY_BACKUP_URL" in *sslmode=*|*sslrootcert=*) echo "::error::..."; exit 1 ;; esac`); na documentação do restore, usar `"postgresql://...?sslmode=verify-full"` (com `PGSSLROOTCERT` do sistema).
- **Teste sugerido**: executar o trecho `case` com `postgresql://u:p@h/db?sslmode=require` e esperar saída 1.
- **Status**: Corrigido (2026-12-18). O passo do backup recusa endereço com `sslmode`/`sslrootcert`/`sslcert`/`sslkey` (teste executa o trecho no bash); a documentação do restore usa `?sslmode=verify-full`

### SEC-012 · [Baixo] A senha das funções viaja em texto claro no `ALTER ROLE ... PASSWORD`
- **Local**: `pipeline/src/one_percent/history/provision.py:535-538`.
- **Categoria**: CWE-532 / CWE-312 (dado sensível em log/armazenamento)
- **Descrição**: o comando envia a senha como literal em texto claro. O Postgres só a transforma em hash SCRAM no servidor; se o provedor registra instruções (`log_statement`, `pg_stat_statements`, logs de consulta do painel), a senha do dono, do escritor e do leitor pode ficar gravada. O código acerta ao não imprimir a senha nem deixá-la subir em exceção (`from None`, só o tipo).
- **Cenário de exploração**: leitura dos logs de consultas do projeto Neon (ou de um ajudante com acesso ao painel) depois de um `provision`.
- **Impacto**: baixo, pois exige acesso ao painel/logs do banco, e a senha é trocada a cada `provision`.
- **Correção recomendada**: gerar o verificador no cliente e enviar só o hash: `conn.pgconn.encrypt_password(password.encode(), role, "scram-sha-256")` (psycopg 3) e `ALTER ROLE ... PASSWORD '<SCRAM-SHA-256$...>'`. Rotacionar as três senhas depois de adotar, se os logs de consulta do Neon estiverem ativos.
- **Teste sugerido**: com banco local, o valor em `pg_authid.rolpassword` começa com `SCRAM-SHA-256$` e o texto claro não aparece no SQL capturado pelo `Gh`/engine falsos.
- **Status**: Pendente de decisão do autor (gerar o verificador SCRAM no cliente muda o fluxo do `provision` e exige rotação das senhas)

### SEC-013 · [Baixo] Texto de fontes externas é impresso no terminal do mantenedor sem remover caracteres de controle
- **Local**: `pipeline/src/one_percent/history/report_commands.py:245-246,276,317-318` (`search`, `sample`, `reviews`) e `:215` (`versions`); nenhuma etapa de coleta remove controles (busca por `isprintable`/`\x1b` em `sources`, `domain`, `publishing`, `history`: nada).
- **Categoria**: CWE-150 / CWE-117 (neutralização de sequências de controle)
- **Descrição**: títulos e URLs vêm de feeds RSS e APIs de terceiros e são impressos crus. Uma sequência ANSI/OSC num título pode reescrever o que o terminal mostra (esconder linhas, forjar uma linha de "avaliação") ou, em terminais antigos, injetar títulos de janela. Nas execuções do Actions, nenhum título é logado (verificado por busca nos `logger.*`), então o risco de `::workflow-command::` não existe hoje.
- **Cenário de exploração**: feed comprometido publica um item com `\x1b]0;...` no título; o item é coletado, guardado e o autor roda `history search`.
- **Impacto**: baixo (manipulação da exibição local).
- **Correção recomendada**: um `printable(text)` que troque caracteres de controle (categoria `C*`, exceto `\n` onde couber) por `?` na impressão dos relatórios; ou sanitizar na coleta, antes de entrar no banco.
- **Teste sugerido**: `search` com um item de título `"a\x1b[2Jb"` imprime sem o `\x1b`.
- **Status**: Corrigido (2026-12-18). `printable()` troca caracteres de controle por `?` em `search`, `sample`, `versions` e `sources`; testes em `tests/unit/test_report_output.py`

### SEC-014 · [Info] Republicação usa a credencial de escrita para uma operação só de leitura, e `republish_run` não tem validação de formato
- **Local**: `.github/workflows/daily-content.yml:111-117` e `:37`; `pipeline/src/one_percent/cli.py:265-290`.
- **Descrição**: `republish` só faz SELECT (`load_stored_day`), mas recebe `HISTORY_DATABASE_URL` (escritor); `HISTORY_BACKUP_URL` (leitor) bastaria. O input `republish_run` chega ao shell **somente por variável de ambiente e entre aspas** (sem `${{ inputs.* }}` em nenhum `run:`), então não há injeção de comando. Um valor que comece com `-` só vira erro do `argparse`. O conteúdo republicado passa por `validate_daily_content` (HTTPS obrigatório nas URLs) e só vale para o dia atual (`PastDayError`).
- **Recomendação**: usar o leitor no passo `Republish stored version` e validar `^[A-Za-z0-9._-]{1,80}$` antes de executar (`case`), ou `type=` no `argparse`. Mudança pequena; sem urgência.
- **Status**: Parcial (2026-12-18). Formato de `republish_run` validado no workflow (`case`, testado no bash) e no CLI (`type=` do argparse). Não feito: usar a credencial de leitura no passo de republicação (muda qual secret chega ao job `generate`)

### SEC-015 · [Info] `purge_expired` como `SECURITY DEFINER` sem necessidade; funções futuras nascem executáveis por todos
- **Local**: `0003_retention_and_previous_date.py:70-71,123-124`.
- **Descrição**: a função é do `history_owner` e só ele executa (`REVOKE ALL ... FROM PUBLIC`, `GRANT EXECUTE ... TO history_owner`; `test_only_the_owner_can_purge`), então `SECURITY DEFINER` não concede nada além do que o dono já tem. O `search_path = public, pg_temp` está correto (o `pg_temp` por último, sem `CREATE` em `public` para o escritor/leitor). O risco é futuro: se alguém conceder `EXECUTE` ao escritor por engano, a função apagaria com poderes do dono (limitada pelos 30 dias e pelas regras internas). Além disso, uma função nova nasce com `EXECUTE` para `PUBLIC` por padrão do Postgres; só a 0003 faz o `REVOKE` à mão.
- **Recomendação**: trocar por `SECURITY INVOKER` (basta, pois o dono executa) ou deixar um comentário de aviso; na 0002 acrescentar `ALTER DEFAULT PRIVILEGES FOR ROLE history_owner IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC` para funções futuras.
- **Status**: Não corrigido: trocar para `SECURITY INVOKER` ou ajustar `ALTER DEFAULT PRIVILEGES` exige migração nova (0004)

### SEC-016 · [Info] Higiene da cadeia de suprimentos no CI
- **Local**: `.github/workflows/ci.yml:265-275,288`; `db-backup.yml:112-113`; ausência de `.github/dependabot.yml`.
- **Descrição**: (1) `pip install -e ".[dev]"` no CI instala `mypy`, `pytest`, `ruff` e `types-*` sem hash nem versão fixa (sem secrets no job, só `contents: read`); (2) o `checkout` do CI não usa `persist-credentials: false` (token só de leitura); (3) o `db-backup` instala o `age` do Ubuntu com `apt-get` sem versão: é a ferramenta que criptografa o backup; (4) sem Dependabot/Renovate, as actions fixadas por SHA e o digest do `postgres:18-alpine` envelhecem sem aviso; (5) o `pip-audit` não roda no CI (rodou hoje, limpo).
- **Recomendação**: `dependabot.yml` para `github-actions`, `pip` e `docker`; um `requirements-dev.lock` com hashes; `persist-credentials: false` no CI; passo opcional de `pip-audit -r pipeline/requirements.lock` no CI; baixar o `age` por release com SHA256 ou conferir `age --version` no log.
- **Status**: Parcial (2026-12-18). `persist-credentials: false` nos dois checkouts do `ci.yml`, com teste de contrato (só o `publish` mantém a credencial). Não feito: Dependabot, lock de dev com hashes, `pip-audit` no CI e `age` fixado (mudam a rotina de PRs e dependências; decisão do autor)

### SEC-017 · [Info] Credencial administrativa do Neon em arquivo local
- **Local**: `.env.local` (não lido; ignorado e fora do histórico do git, conforme `git check-ignore` e `git log --all`); uso em `docs/ops/historico.md:24-28` (`--env-file .env.local --env-var DATABASE_URL_UNPOOLED`).
- **Descrição**: o `provision` usa o endereço do dono do projeto Neon (`neondb_owner`), que fica em texto claro no disco. Não é falha do repositório, mas é a credencial mais poderosa do sistema e só é necessária durante o `provision`/restauração.
- **Recomendação**: apagar a linha de `.env.local` depois do `provision` (ou guardá-la só no gerenciador de senhas) e, se esse arquivo veio de integração do Neon com outra ferramenta, rotacionar a senha do `neondb_owner` no painel. Manter o disco com criptografia.
- **Status**: Pendente de decisão do autor (ação local: apagar a linha de `.env.local` e rotacionar a senha no Neon)

## Verificações sem achado

- **Credenciais e logs**: a chave da Anthropic existe só no passo `Generate content` (e no de pré-checagem); o escritor, só nos passos que o usam; o dono, só no passo de `db-migrate`/`db-purge`. Nada é interpolado em `run:` (`${{ }}` só em `env:`, `if:`, `concurrency`, e `github.event_name` fixo). Os comandos `history` e o guard imprimem só `type(error).__name__`; `_describe` inclui apenas as revisões do esquema; o `emit_alert` não leva texto externo. `params` guardados no banco (`cli.py:_run_start`) trazem só flags e `settings.model_dump`, sem segredo (`config/settings.py` não tem campo de chave). Sondagem do SQLAlchemy: sem log de SQL/parâmetros mesmo com `INFO`.
- **Permissões do banco**: `roles.sql` cria `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION`, sem senha, idempotente; `0002` concede SELECT a ambos, INSERT só ao escritor, `REVOKE INSERT` em `alembic_version`, `ALTER DEFAULT PRIVILEGES` para tabelas futuras; sem UPDATE/DELETE/TRUNCATE nem permissão em sequências (colunas `Identity(always=True)`). Os testes `test_permissions.py` e `test_retention.py` cobrem escritor sem UPDATE/DELETE, leitor sem INSERT, só o dono executando `purge_expired`, e recusa de prazo menor que 30 dias (a função também recusa `NULL`). O `purge` remove só dado bruto vencido que nenhum card publicado usa.
- **Workflows**: `permissions: {}` global e `contents: read` por job (`contents: write` só em `publish`); todas as actions por SHA verificado e imagem do Postgres por digest; sem `pull_request_target`; CI sem secrets; `db-migrate` e `db-purge` com `environment: production` e `if: main`; `concurrency` presente. O artefato do site não carrega nada do banco (`persist-credentials: false` no `generate`).
- **Backup**: o `.dump` bruto só existe em `RUNNER_TEMP`, é apagado depois do `age`, o upload pega só `*.age` com `if-no-files-found: error`, e o passo de criptografia aborta se o recipient não começa com `age1` (a chave privada nunca entra no GitHub; `docs/ops/historico.md` manda guardá-la fora do repositório). O dump usa `--no-owner --no-privileges`. A conferência de contagens (antes ≤ cópia ≤ depois) e a revisão do Alembic são checadas.
- **SQL**: todas as consultas usam `text()` com parâmetros nomeados ou SQLAlchemy Core; o único `f"..."` em `search.py:113` concatena fragmentos fixos (`_CARDS`/`_ITEMS`), e o termo vai por `websearch_to_tsquery(:term)`. `purge` passa `:days` como parâmetro. `provision` monta o `ALTER ROLE` com `psycopg.sql.Identifier`/`Literal` (nome de função de lista fixa).
- **Prompt injection (reprocess)**: o reprocessamento realimenta ao LLM só o que foi coletado das fontes (`item_contents`), nunca a saída anterior do LLM (`raw_response` fica só guardada), então não há injeção de segunda ordem. `user_message` aplica `html.escape` a título, texto e fonte dentro de `<item>`, o prompt de sistema trata o conteúdo como dado, a saída é um JSON com schema fechado (`additionalProperties: false`), limites de tamanho passam por `shorten`, e o dia vira `validate_daily_content` (URLs `https`) antes de ser gravado. O reprocess é só de linha de comando local, não roda em workflow. Risco residual: quem tiver a credencial do escritor pode inserir um item com texto de ataque numa execução e depois pedir o reprocessamento; o efeito fica dentro do contrato do card e exige ação humana para publicar (a republicação é manual, só do dia atual).
- **Dependências**: `pyproject.toml` com mínimos e `requirements.lock` com 35 pacotes e hashes (`pip-compile --generate-hashes`), instalados com `--require-hashes`; `pip-audit` limpo hoje. Os pacotes novos da 003 (`sqlalchemy`, `alembic`, `psycopg[binary]`, `certifi`) estão no lock e batem com o `pyproject`.

## Decisões pendentes

1. **Conferir no GitHub (não verificável por código)**: Settings > Environments > `production` (revisor obrigatório, política "só `main`"); Settings > Secrets (confirmar que `HISTORY_MIGRATION_URL` está só no ambiente e que `HISTORY_DATABASE_URL`/`HISTORY_BACKUP_URL`/`HISTORY_BACKUP_AGE_RECIPIENT` estão no repositório); proteção do branch `main`; permissão padrão do `GITHUB_TOKEN` (somente leitura); 2FA da conta. Resultado orienta o SEC-009 e o SEC-010.
2. **Backup**: a decisão de manter o backup como artefato num repositório público (90 dias) é segura enquanto a chave privada `age` existir só no gerenciador de senhas; o plano de perda da chave (nova chave + novo backup) está no documento de operação. Considerar um segundo destinatário `age` (chave de reserva offline), decisão do autor.
3. **Rotação periódica** das três senhas pelo `provision` (por exemplo a cada 90 dias) e logo depois de qualquer incidente de token.
4. **Ordem de correção sugerida**: SEC-009 (e o teste), SEC-010 (uma linha no `db-backup`), SEC-011, depois os de Baixo/Info em lote. Em seguida, rodar `dev-review-fix` com este relatório.
