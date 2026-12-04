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

**3. Criar as credenciais e os secrets.** Um comando só: cria as funções do banco, gera uma senha forte para cada uma, troca as senhas, cria o ambiente `production` (você como revisor obrigatório, só o branch `main`) e cadastra `HISTORY_DATABASE_URL` (repositório) e `HISTORY_MIGRATION_URL` (ambiente `production`). Ele mostra host, banco e repositório e pede confirmação; nenhuma senha é impressa ou gravada.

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

Rodar o `provision` de novo troca as senhas das três funções e substitui os dois secrets; a próxima execução já usa as novas. As senhas antigas deixam de funcionar na hora.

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

Quando o banco voltar, o job `confirm` de cada execução roda `import-site`: ele grava os dias que o site ainda serve (os últimos 7, `content.retention_days`) e que o banco não tem, já confirmados. O que perdeu a janela de 7 dias só volta de um backup (Fase 4).

Para recuperar sem esperar a próxima execução:

```powershell
$env:HISTORY_DATABASE_URL = (Select-String -Path .env.local -Pattern '^DATABASE_URL_UNPOOLED=(.+)$').Matches[0].Groups[1].Value.Trim('"')
pipeline\.venv\Scripts\python.exe -m one_percent history import-site
```

Plano gratuito cheio (1 GB): o Neon bloqueia novas escritas e mantém as leituras. O efeito é o mesmo de um banco fora do ar; veja o aviso de cota (Fase 4) e a nota de custo no plan da spec 003.
