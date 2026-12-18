# Histórico de publicações: ativação e operação

O histórico (spec 003, ADR 0008) fica num Postgres no Neon. O app não depende dele: se o banco cair, o dia é publicado do mesmo jeito.

Todos os comandos abaixo são PowerShell, uma linha cada, e rodam a partir da pasta `one-percent`. O `gh` usa a conta `WallaceJunior14` sem trocar a conta ativa:

```powershell
$env:GH_TOKEN = gh auth token --user WallaceJunior14
```

## Ativação (uma vez)

**1. Banco no Neon.** Já existe: projeto `one-percent`, em São Paulo. O endereço do dono do banco está em `.env.local`, que o git ignora, na variável `DATABASE_URL_UNPOOLED` (conexão direta). A outra variável usa o `-pooler`, que recusa os limites de tempo do código.

**2. Enviar o código.** Os workflows novos precisam estar no `main`.

```powershell
git status --short
git add .github pipeline docs specs/003-historico-de-publicacoes README.md
git commit -m "feat: histórico de publicações (spec 003)"
git push origin main
```

**3. Criar as credenciais e os secrets.** Um comando só: cria as funções do banco, gera uma senha forte para cada uma, troca as senhas, cria o ambiente `production` (você como revisor obrigatório, só o branch `main`); se o ambiente já existe, o comando confere essas duas regras antes de gravar o secret do dono e para, sem alterar o banco, se faltar uma delas e cadastra `HISTORY_DATABASE_URL` (escritor, repositório), `HISTORY_BACKUP_URL` (leitor, repositório) e `HISTORY_MIGRATION_URL` (dono, ambiente `production`). Ele mostra host, banco e repositório e pede confirmação; nenhuma senha é impressa ou gravada.

```powershell
pipeline\.venv\Scripts\python.exe -m one_percent history provision --repo WallaceJunior14/one-percent --env-file .env.local --env-var DATABASE_URL_UNPOOLED
```

Se algo falhar no meio, a mensagem diz o que repetir; repetir é seguro (só troca as senhas de novo).

**4. Aplicar a migração.**

```powershell
gh workflow run db-migrate.yml --repo WallaceJunior14/one-percent --ref main
```

Abra a aba **Actions** do repositório e aprove o job (ambiente `production`). Para acompanhar:

```powershell
gh run list --workflow db-migrate.yml --repo WallaceJunior14/one-percent --limit 1
```

A T322 termina quando essa execução fica verde.

**5. Conferir.** A próxima execução do conteúdo diário já grava no banco. Para não esperar, dispare uma agora (sem `skip_if_published`, o dia é regerado e custa ~US$ 0,02):

```powershell
gh workflow run daily-content.yml --repo WallaceJunior14/one-percent --ref main
```

Quando terminar, veja o job `confirm` (confirmação e importação dos dias que o site ainda serve):

```powershell
$id = gh run list --workflow daily-content.yml --repo WallaceJunior14/one-percent --limit 1 --json databaseId --jq ".[0].databaseId"
gh run view $id --repo WallaceJunior14/one-percent --log | Select-String "confirmado|importados|histórico"
```

E leia o dia direto do banco, idêntico ao publicado (troque a data):

```powershell
$env:HISTORY_DATABASE_URL = (Select-String -Path .env.local -Pattern '^DATABASE_URL_UNPOOLED=(.+)$').Matches[0].Groups[1].Value.Trim('"')
pipeline\.venv\Scripts\python.exe -m one_percent history day 2026-12-04
```

Ao terminar, limpe as variáveis da sessão:

```powershell
Remove-Item Env:HISTORY_DATABASE_URL
```

## Trocar as credenciais

Rodar o `provision` de novo troca as senhas das três funções e substitui os três secrets; a próxima execução já usa as novas. As senhas antigas deixam de funcionar na hora.

```powershell
pipeline\.venv\Scripts\python.exe -m one_percent history provision --repo WallaceJunior14/one-percent --env-file .env.local --env-var DATABASE_URL_UNPOOLED
```

Se a senha do **dono do banco** vazar, redefina-a no console do Neon (**Roles**), atualize o `.env.local` e rode o comando acima. Essa senha nunca fica no GitHub.

Para desligar o histórico sem apagar nada, remova o secret; o pipeline volta a rodar como antes:

```powershell
gh secret delete HISTORY_DATABASE_URL --repo WallaceJunior14/one-percent
```

## Se o banco cair

Nada a fazer na hora. O dia é publicado normalmente e a execução mostra o aviso `histórico indisponível, o dia segue sem ele`.

Quando o banco voltar, o job `confirm` de cada execução roda `import-site`: ele grava os dias que o site ainda serve (os últimos 7, `content.retention_days`) e que o banco não tem, já confirmados. O que perdeu a janela de 7 dias só volta de um backup (seção "Backup").

Para recuperar sem esperar a próxima execução:

```powershell
$env:HISTORY_DATABASE_URL = (Select-String -Path .env.local -Pattern '^DATABASE_URL_UNPOOLED=(.+)$').Matches[0].Groups[1].Value.Trim('"')
pipeline\.venv\Scripts\python.exe -m one_percent history import-site
```

Plano gratuito cheio (1 GB): o Neon bloqueia novas escritas e mantém as leituras. O efeito é o mesmo de um banco fora do ar; veja o aviso de cota (seção "Alertas") e a nota de custo no plan da spec 003.

## Backup semanal (T341, T342)

O workflow `db-backup.yml` roda aos domingos (05:41 UTC) e quando você pedir. Ele faz o dump com a credencial de **leitura** (`HISTORY_BACKUP_URL`), restaura numa cópia temporária do Postgres, confere as contagens de todas as tabelas e só então criptografa com `age` e guarda o arquivo `history-AAAAMMDD.dump.age` por 90 dias, como artefato da execução. O artefato fica num repositório público, mas só abre com a chave privada, que é só sua. Sem a chave, o backup não serve: por isso o passo 2 abaixo vem antes de tudo.

Quem já rodou o `provision` antes da Fase 4 precisa rodá-lo de novo: ele cadastra o secret `HISTORY_BACKUP_URL` (troca as senhas, como sempre).

### Configurar (uma vez, **autor**)

**1. Gerar a chave.** Instale o `age` (`winget install FiloSottile.age`) e gere o par em uma pasta fora do repositório:

```powershell
New-Item -ItemType Directory -Force $HOME\age | Out-Null
age-keygen -o $HOME\age\one-percent-backup.txt
```

O comando imprime `Public key: age1...`. Essa é a chave **pública**; o arquivo guarda a **privada** (linha `AGE-SECRET-KEY-...`).

**2. Guardar a privada.** Copie o conteúdo inteiro de `one-percent-backup.txt` para o gerenciador de senhas (uma nota segura, "one-percent backup age key"). Confira que a cópia abre. Só depois apague o arquivo do disco:

```powershell
Remove-Item $HOME\age\one-percent-backup.txt
```

Se perder a privada, os backups existentes não abrem mais; gere outra chave e repita o passo 3.

**3. Cadastrar a chave pública.** Cole a `age1...` quando o `gh` pedir (ela não é secreta, mas o workflow lê do secret):

```powershell
$env:GH_TOKEN = gh auth token --user WallaceJunior14
gh secret set HISTORY_BACKUP_AGE_RECIPIENT --repo WallaceJunior14/one-percent
```

**4. Abrir um backup real.**

```powershell
gh workflow run db-backup.yml --repo WallaceJunior14/one-percent --ref main
$id = gh run list --workflow db-backup.yml --repo WallaceJunior14/one-percent --limit 1 --json databaseId --jq ".[0].databaseId"
gh run watch $id --repo WallaceJunior14/one-percent
```

Com a execução verde, baixe o artefato e abra com a chave privada (cole-a num arquivo temporário e apague depois):

```powershell
gh run download $id --repo WallaceJunior14/one-percent --name history-backup --dir $HOME\age\backup
age --decrypt -i $HOME\age\one-percent-backup.txt -o $HOME\age\history.dump (Get-ChildItem $HOME\age\backup\*.age)
```

O secret `HISTORY_BACKUP_URL` deve ficar sem `sslmode` nem `sslrootcert`: o workflow `db-backup` recusa o endereço que os traga, porque eles anulariam a verificação do certificado (o `provision` já grava o endereço sem eles).

O dump abre com `pg_restore --list $HOME\age\history.dump` (traz o cliente do Postgres). Depois, apague a chave e as cópias da pasta `$HOME\age`. A T342 termina quando um backup real abriu assim.

### Restaurar

Crie um banco novo (Neon ou local), rode `pg_restore --no-owner --dbname "<endereço>?sslmode=verify-full" history.dump` (sem `sslmode`, o padrão do libpq é `prefer`, que nem exige TLS) e rode o `provision` apontando para ele (cria as funções e troca os secrets). As permissões são refeitas pela migração: aplique `db-migrate.yml` se o `alembic_version` do dump estiver atrás.

## Limpeza dos dados brutos (T340)

Os dados brutos (`item_contents`, `observations`, `summaries`) vencem em `history.raw_retention_days` (180 dias, mínimo 30 no próprio banco); o que um card publicado usa nunca é apagado. A limpeza é a função `purge_expired`, criada pela migração 0003, e **só o dono do banco pode executá-la**. Por isso ela não roda sozinha: o workflow `db-purge.yml` é manual, só no `main`, e usa o ambiente `production` (a credencial do dono, com a sua aprovação). O escritor do workflow diário, que processa conteúdo externo, não consegue apagar nada.

```powershell
gh workflow run db-backup.yml --repo WallaceJunior14/one-percent --ref main
# espere ficar verde, depois:
gh workflow run db-purge.yml --repo WallaceJunior14/one-percent --ref main
```

Aprove o job na aba **Actions**. A saída mostra quantas linhas foram apagadas. Com o volume estimado, a primeira limpeza útil só acontece depois de 180 dias de histórico; o aviso de cota (abaixo) diz quando adiantar.

Aplique a migração 0003 antes (`db-migrate.yml`). Até lá o código continua gravando normalmente nas tabelas da revisão 0002, sem a data do card anterior.

## Alertas (T343)

O job `confirm` do workflow diário roda `history alerts` e mostra, como aviso amarelo na execução, quando:

- o banco usa 80% ou mais da cota (`history.quota_mb` e `history.quota_alert_ratio` do `pipeline.yaml`; pelo tamanho do banco, `pg_database_size`);
- uma fonte falhou em cada um dos 3 últimos dias coletados.

O comando nunca falha a execução: se não conseguir verificar, ele mesmo vira um aviso. Para ver agora (use `--json` para a saída estruturada):

```powershell
pipeline\.venv\Scripts\python.exe -m one_percent history alerts
```

Cota perto do fim: reduza `history.raw_retention_days`, rode a limpeza acima ou passe ao plano pago do Neon.

## Consultas do mantenedor (T350 a T353)

Todas são só leitura (funcionam com a credencial `history_reader`) e aceitam `--json`. Defina `HISTORY_DATABASE_URL` com o endereço do banco e rode da pasta `pipeline`:

```powershell
.venv\Scripts\python.exe -m one_percent history cost [--month AAAA-MM]
.venv\Scripts\python.exe -m one_percent history sources [--days 30]
.venv\Scripts\python.exe -m one_percent history ops [--from AAAA-MM-DD] [--to AAAA-MM-DD]
.venv\Scripts\python.exe -m one_percent history search "termo" [--from ..] [--to ..] [--area ..] [--subarea ..] [--source ..] [--type news|paper] [--decision ..] [--status published|discarded]
.venv\Scripts\python.exe -m one_percent history export --out pasta   # um <tabela>.jsonl por tabela
.venv\Scripts\python.exe -m one_percent history export --table days > days.jsonl
```

- **`cost`**: soma o custo estimado de todas as execuções do mês (publicadas, repetidas e as que falharam) e os tokens, compara com `budget.monthly_usd` e projeta os dias restantes (acumulado + média por dia com execução x dias que faltam). Com menos de `budget.projection_min_days` dias com execução no mês, não há projeção (`"projection": "insufficient_history"`). Execuções com custo desconhecido ficam fora da soma e são contadas em `unknown_cost_runs`. O alerta de orçamento do `run` usa a mesma conta (acumulado do mês mais esta execução); sem banco ou sem histórico suficiente, vale a regra da spec 002 (custo desta execução x 30).
- **`sources`**: por fonte, as execuções em que falhou (data, motivo, tentativas) e há quantos dias coletados seguidos falha (repetir o dia não soma; execuções puladas não contam).
- **`ops`**: por dia, da última execução não pulada: itens coletados por fonte, descartes por motivo, cards por área, encurtamentos, alertas e custo.
- **`search`**: busca no título e no resumo. Cards publicados (confirmados) usam o índice de texto em português; itens coletados que não viraram card usam a configuração `simple`. O termo é opcional; sem ele, só os filtros valem. `--decision card` ou `--status published` limitam aos cards.
- **`export`**: JSON Lines (uma linha por registro; datas em ISO 8601, custo como texto decimal). As tabelas não guardam segredos. Para restaurar o banco use o backup (`pg_dump`); o export serve para ler o histórico sem depender do serviço.

## Reprocessar, republicar e avaliar (T360 a T363)

Reprocessar e avaliar gravam no banco: use a credencial `history_writer` em `HISTORY_DATABASE_URL`. Uma credencial `history_reader` lê (`versions`, `sample`, `review --report`), mas não grava (`reprocess`, `review`). Nenhuma migração nova foi necessária: o `history_writer` já tem `INSERT` em todas as tabelas, inclusive `card_reviews`.

```powershell
.venv\Scripts\python.exe -m one_percent reprocess RUN [--settings outro.yaml] [--limit N]
.venv\Scripts\python.exe -m one_percent history versions AAAA-MM-DD [--json]
.venv\Scripts\python.exe -m one_percent history sample [--week AAAA-MM-DD] [--size 10] [--json]
.venv\Scripts\python.exe -m one_percent history review ID --verdict accurate|inaccurate [--note "texto"]
.venv\Scripts\python.exe -m one_percent history review --report [--from ..] [--to ..] [--json]
```

- **`reprocess RUN`**: `RUN` é o `external_id` da execução (aparece em `history ops` e `history versions`). Refaz janela, deduplicação, ranking e resumo a partir dos itens guardados dessa execução, com a data de referência original (o `generatedAt` do dia, ou o início da execução se ela falhou). Não toca nas fontes e **não publica**: grava uma nova execução (`trigger = reprocess`, `origin_run_id` apontando para a original) com uma nova versão do dia; a original fica intacta. Chama o LLM de verdade (sem `--fake`, para resumos falsos não entrarem no histórico), com o mesmo teto de itens e o mesmo alerta de orçamento do dia a dia, e os itens guardados vão como dados dentro de `<item>`, como na coleta. O custo entra no mês **da data do dia reprocessado** (`history cost`). Reprocessamentos não alteram `history sources` nem `history ops`, que descrevem só execuções que coletaram. Os itens brutos vencem (`history.raw_retention_days`): depois disso o reprocessamento falha com mensagem clara.
- **`history versions DATA`**: as versões do dia lado a lado (execução de origem, gatilho, status, modelo, custo e cards de cada uma; `rascunho` = ainda não publicada).
- **Republicar** (H5-3): Actions > Daily content > Run workflow, campo `republish_run` com o `external_id` da versão. Só aceita uma versão do **dia atual**; valida o contrato e o mínimo de cards de novo e termina com erro, sem mexer no site, se algo falhar. Não usa a chave da API nem as fontes. O passo `confirm` confirma depois no histórico a versão que o site passou a servir.
- **`history sample`**: cards publicados (confirmados) da semana, ainda sem avaliação, um de cada área antes de repetir uma (tipos alternados); a amostra se repete para a mesma semana. Mostra o `ID` de cada card.
- **`history review`**: grava a avaliação (preciso/impreciso e nota) ligada ao card, ao dia e ao modelo do resumo (cards de dias importados ficam como modelo `unknown`). Avaliar o mesmo card de novo grava outra linha; vale a última. `--report` mostra a taxa de imprecisão por semana (segunda-feira da semana do dia do card) e por modelo.

