# Plan 004 — App instalável

- **Status**: Aguardando aprovação (2026-12-04)
- **Spec**: [spec.md](./spec.md)

## Resumo

O GitHub Actions valida a versão, o EAS Build gera e assina o APK, e o APK é publicado numa release do GitHub. Correções de telas, textos e imagens chegam pelo EAS Update. O código do app muda pouco: um link no aviso de atualização e a versão na tela de progresso.

## Stack

| Necessidade | Escolha | Motivo |
|---|---|---|
| Gerar e assinar o APK | EAS Build, plano gratuito | Até 15 builds Android por mês. A chave fica no EAS, e não no GitHub |
| Distribuir | Releases do GitHub | Gratuito, com link estável: `releases/latest` |
| Correções sem reinstalar | `expo-updates` + EAS Update, plano gratuito | Até 1.000 usuários por mês |
| Compatibilidade das correções | `runtimeVersion` com política `fingerprint` | Muda sozinho quando a parte nativa muda; não depende de alguém lembrar |
| Número interno da versão (`versionCode`) | Guardado no EAS, com incremento automático | O build não precisa fazer commit |
| Tela de abertura | `expo-splash-screen` | Tem imagem e cor próprias para o tema escuro |
| Versão instalada | `expo-application` | Lê a versão do APK. A do `app.json` pode vir de uma correção |

Os pacotes novos entram com `npx expo install`, que escolhe as versões do SDK 58. O `eas-cli` é chamado com versão fixa.

## Arquitetura

```
Versão (APK)                              Correção
tag vX.Y.Z                                disparo manual no main
    │                                         │
 check: tag no main, versões iguais,       check: CI verde no commit,
        CI verde no commit                        mesmo runtime do último APK
    │                                         │
 build: EAS Build → APK                    update: EAS Update, canal production
    │                                         │
 publish: release do GitHub                celular baixa ao abrir
    │                                      e aplica na abertura seguinte
 celular instala pelo link
```

- **Publicar correção é manual.** Um push no `main` não muda o app de ninguém.
- **Um erro cancela tudo.** Cada etapa só roda se a anterior passar.
- **Permissões separadas.** O job com o token do Expo só lê o repositório. O job que cria a release não recebe o token.

## Estrutura de pastas

```
app/
├── eas.json                              # perfil production: APK, canal production
├── app.json                              # ícones, abertura, updates, runtimeVersion, downloadUrl
├── assets/                               # ícones e imagem de abertura novos
├── scripts/releaseCheck.ts               # confere tag, versões e CHANGELOG; extrai as notas
└── src/
    ├── features/appInfo/versionLabel.ts  # texto "Versão 0.2.0 · correção a1b2c3d4"
    ├── shared/config/buildConfig.ts      # passa a ler também downloadUrl
    └── shared/ui/UpdateNotice.tsx        # aviso com link, usado nos 2 lugares atuais
.github/workflows/app-release.yml         # novo
.github/workflows/app-update.yml          # novo
docs/ops/instalar-app.md                  # guia do leitor
docs/ops/publicar-app.md                  # guia do mantenedor
docs/adr/                                 # ADR: EAS para build e atualizações
LICENSE
```

Os dois workflows são arquivos novos; `ci.yml` não muda. A spec 003 está em andamento em `.github/` e `pipeline/`, então eles serão criados depois de combinar com aquela sessão.

## Contratos

**`app.json`** (só o que é novo):

```jsonc
"runtimeVersion": { "policy": "fingerprint" },
"updates": {
  "url": "https://u.expo.dev/<id do projeto>",
  "checkAutomatically": "ON_LOAD",
  "fallbackToCacheTimeout": 0      // abre na hora; a correção vale na próxima abertura
},
"android": { "allowBackup": false },  // ver decisão 1
"extra": { "downloadUrl": "https://github.com/wallacejunior14/one-percent/releases/latest" }
```

**`releaseCheck.ts`**: recebe a tag e falha com a diferença encontrada se ela não for igual à versão de `app.json`, de `package.json` e de uma seção do `CHANGELOG.md`. Se tudo bater, devolve o texto dessa seção, que vira as notas da release.

**Release do GitHub**: `one-percent.apk` e `runtime-version.txt`. O segundo permite que a publicação de correção recuse um código que exige APK novo, em vez de publicar algo que não chegaria a ninguém.

**`versionLabel`**: função pura que recebe `{ version, updateId }`, com `updateId` nulo quando não há correção aplicada.

A primeira versão distribuída será a **0.2.0**. A 0.1.0 está no CHANGELOG, mas nunca foi distribuída.

## Estratégia de testes

| Tipo | O que cobre | Ferramenta |
|---|---|---|
| Unitário | `releaseCheck` (cada divergência), `versionLabel`, leitura de `downloadUrl` | Jest |
| Componente | O aviso abre o link; a tela de progresso mostra a versão | RNTL |
| Configuração | `app.json` e `eas.json`: identidade, busca que não atrasa a abertura, APK, canal | Jest |
| Dados locais | Dados gravados pela 0.1.0 continuam legíveis | `localData.test.ts`, já existe |
| Ensaio | Uma release e uma correção de teste, incluindo voltar a correção | Workflows reais |
| Aceitação | H1 a H4 num celular real, com roteiro no guia de publicação | Manual |

Nos testes, `expo-updates`, `expo-application` e a abertura de links são substituídos por fakes injetados, como já é feito em `dependencies.ts`.

## Rastreabilidade

| Requisito | Onde é atendido |
|---|---|
| RF-301, RF-302 | `eas.json`, `app-release.yml`, release do GitHub |
| RF-303 | `assets/`, `app.json` |
| RF-304, RF-305 | `expo-updates`, `runtimeVersion`, `app-update.yml` |
| RF-306 | `UpdateNotice`, `downloadUrl` |
| RF-307 | Mesma chave e identidade; `localData.test.ts`; teste no celular |
| RF-308, RF-309 | Etapa `check` dos workflows, `releaseCheck.ts` |
| RF-310 | `versionLabel`, tela de progresso |
| RF-311, RF-312 | `docs/ops/`, `LICENSE` |
| RNF-301 | Planos gratuitos, sem cartão cadastrado no Expo |
| RNF-302, RNF-303 | Chave no EAS, com cópia fora dele; token num ambiente do GitHub restrito ao `main` e às tags `v*` |
| RNF-304 | Guia de instalação informa o identificador aleatório (ver riscos) |
| RNF-305, RNF-306 | `fallbackToCacheTimeout: 0`; roteiro no celular |

## Decisões para aprovar

1. **Backup automático do Android desligado.** Ligado, ele copiaria o histórico para a conta Google do leitor, e a spec 001 (RNF-004) diz que os dados ficam só no celular. O efeito é que trocar de celular recomeça do zero. Se preferir manter os dados na troca, ajusto a spec 001 e deixo ligado.
2. **EAS em vez de gerar o APK no próprio GitHub.** Gerar no GitHub não teria limite de builds, mas exigiria guardar a chave de assinatura lá e manter o ambiente Android. As correções usariam o EAS do mesmo jeito.

## O que depende do autor

1. Criar a conta gratuita no Expo e entrar nela pelo terminal.
2. Criar o token de acesso do Expo e salvá-lo no GitHub.
3. Escolher o ícone.
4. Guardar a cópia da chave de assinatura fora do EAS, depois do primeiro build.
5. Testar no celular.

O guia de publicação terá o passo a passo de 1, 2 e 4.

## Riscos

- **Identificador técnico**: o `expo-updates` envia ao Expo um código aleatório por instalação, o sistema operacional e o id do projeto ([explicação do Expo](https://expo.dev/privacy-explained)). Não envia preferências nem histórico.
- **Volta automática limitada**: o `expo-updates` só volta sozinho se a correção falhar antes de mostrar a primeira tela, e o Expo avisa que esse comportamento [pode mudar](https://docs.expo.dev/eas-update/error-recovery/). Para os outros casos, o guia terá o comando que republica a correção anterior.
- **`runtimeVersion` diferente entre máquinas**: não há confirmação oficial de que Windows e Linux geram o mesmo valor. Por isso, versões e correções só são publicadas pelo GitHub Actions. Se o ensaio mostrar diferença, a política passa a ser `appVersion`.
- **Mudar o endereço do conteúdo exige APK novo**: o bloco `extra` do `app.json` entra no cálculo do `runtimeVersion`.
- **Campo do link do APK**: o código do `eas-cli` usa dois nomes (`buildUrl` e `applicationArchiveUrl`). O primeiro build confirma qual vale.
- **Tema escuro fora do Expo Go**: confirmar no primeiro build se o Android exige o pacote `expo-system-ui` para seguir o tema do sistema.
- **Clarão na abertura**: o fundo da navegação passa a usar a cor do tema. Se ainda houver clarão no celular, a tela de abertura fica até o feed aparecer.
- **Fila do plano gratuito**: um build pode demorar. O workflow espera até 3 horas; depois disso, basta repetir.

## Histórico

| Data | Mudança | Motivo |
|---|---|---|
| 2026-12-04 | Criação | Spec aprovada |
