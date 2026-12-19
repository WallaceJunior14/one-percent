# Tasks 004 — App instalável

Spec: [spec.md](./spec.md) · Plan: [plan.md](./plan.md)

Cada task segue Red → Green → Refactor: o teste indicado é escrito primeiro e precisa falhar antes da implementação.

Legenda: `[ ]` pendente · `[x]` feita · `[P]` pode ser feita em paralelo · **[Autor]** depende de conta, credencial, escolha ou aparelho do autor

Ordem: o código do app e a configuração (fases 1 e 2) rodam só com testes locais. Nada é publicado antes da fase 3, e a primeira versão só vai a outra pessoa depois da fase 6 (RNF-306). As tasks que mexem em `.github/` (T433, T434) só começam depois de combinar com a sessão da spec 003.

## Fase 0 — Base

- [ ] T400 ADR: EAS para build e atualizações, em vez de gerar o APK no GitHub (alternativas, custo, onde fica a chave)
  - Teste: —
  - Cobre: RNF-301, RNF-303
- [ ] T401 [P] `LICENSE` com todos os direitos reservados
  - Teste: `config/license.test.ts` — `repository_declares_license_terms`
  - Cobre: RF-312
- [x] T402 Instalar `expo-updates`, `expo-application` e `expo-system-ui` com `npx expo install`; `eas-cli` com versão fixa nos workflows
  - Teste: `npm test` e `npm run typecheck` continuam verdes
  - Cobre: RF-304, RF-310

## Fase 1 — Aviso de atualização e versão visível (H4, H6)

- [x] T410 `buildConfig` lê `extra.downloadUrl` e rejeita valor ausente ou que não seja https
  - Teste: `buildConfig.test.ts` — `reads_download_url`, `rejects_missing_or_insecure_download_url`
  - Cobre: RF-306
- [x] T411 `UpdateNotice`: aviso "Atualize o app" que abre `downloadUrl` (abertura de link injetada)
  - Teste: `UpdateNotice.test.tsx` — `opens_download_page_when_pressed`
  - Cobre: RF-306, H4.1
- [x] T412 Trocar os 2 avisos atuais (`DailyFeed`, `FeedScreen`) por `UpdateNotice`
  - Teste: `FeedScreen.test.tsx` — `outdated_notice_links_to_download_page`; `DailyFeed.test.tsx` já cobre o texto do aviso (arquivo fora de escopo, não alterado)
  - Cobre: RF-306
- [x] T413 [P] `versionLabel({ version, updateId })`: "Versão 0.2.0" ou "Versão 0.2.0 · correção a1b2c3d4"
  - Teste: `versionLabel.test.ts` — `shows_only_version_without_update`, `shows_short_update_id_when_applied`
  - Cobre: RF-310
- [x] T414 Tela de progresso mostra a versão (versão do APK via `expo-application`, `updateId` via `expo-updates`, ambos injetados)
  - Teste: `ProfileScreen.test.tsx` — `shows_installed_version_and_applied_update`
  - Cobre: RF-310, H6.1

## Fase 2 — Configuração, identidade e correções (H1, H2, H3)

- [x] T420 `app.json` de correções: `runtimeVersion` com política `fingerprint`, `updates` com `checkAutomatically: ON_LOAD` e `fallbackToCacheTimeout: 0`, `android.allowBackup: false`, `extra.downloadUrl`
  - Teste: `appConfig.test.ts` — `uses_fingerprint_runtime`, `update_check_does_not_delay_launch`, `backup_is_disabled`, `keeps_package_identity`
  - Cobre: RF-304, RF-305, RNF-302, RNF-305
- [x] T421 [P] `eas.json`: perfil `production` gera APK, canal `production`, `versionCode` remoto com incremento automático
  - Teste: `appConfig.test.ts` — `production_profile_builds_apk_on_production_channel`
  - Cobre: RF-301
- [x] T422 **[Autor]** Escolher o ícone entre 2 ou 3 opções simples feitas de "1%" e das cores do app (decisão 4 da spec). Se a [spec 005](../005-redesenho-identidade/spec.md) for aprovada antes, este ícone é provisório _(escolhida: opção B, "1%" azul claro sobre `#0F1115`)_
  - Teste: —
  - Cobre: RF-303
- [x] T423 Ícone adaptável, ícone monocromático e de notificação, tela de abertura com `expo-splash-screen` e cor para os temas claro e escuro; sem imagens do modelo inicial
  - Teste: `appConfig.test.ts` — `uses_project_icons_not_template_assets`, `splash_has_light_and_dark_variants`; conferência visual em círculo, quadrado arredondado e monocromático
  - Cobre: RF-303, H2.1, H2.2
- [x] T424 Fundo da navegação com a cor do tema para a abertura não dar clarão
  - Teste: `theme.test.tsx` — `navigation_background_matches_theme`
  - Cobre: H2.3

## Fase 3 — Publicação repetível (H5)

- [x] T430 `scripts/releaseCheck.ts`: falha se a tag diferir da versão do `app.json`, do `package.json` ou de uma seção do `CHANGELOG.md`; se tudo bater, devolve o texto da seção
  - Teste: `releaseCheck.test.ts` — `fails_when_tag_differs_from_app_json`, `fails_when_tag_differs_from_package_json`, `fails_when_changelog_section_is_missing`, `returns_changelog_section_when_all_match`
  - Cobre: RF-309, H5.3
- [ ] T431 **[Autor]** Criar a conta gratuita no Expo sem cadastrar cartão, entrar pelo terminal e vincular o projeto (`eas init`)
  - Teste: `eas whoami` mostra a conta
  - Cobre: RNF-301
- [ ] T432 **[Autor]** Criar o token do Expo e salvá-lo num ambiente do GitHub restrito ao `main` e às tags `v*`
  - Teste: o workflow de ensaio lê o token só nesses refs
  - Cobre: RNF-303
- [ ] T433 `app-release.yml`: `check` (tag no `main`, versões iguais, CI verde) → `build` (EAS Build, APK) → `publish` (release do GitHub com `one-percent.apk` e `runtime-version.txt`); o job com o token só lê o repositório e o que cria a release não recebe o token _(escrito; ambiente `expo` com secret `EXPO_TOKEN`; falta actionlint e o ensaio da T435)_
  - Teste: `workflow lint` (actionlint) e ensaio em T435
  - Cobre: RF-301, RF-308, RF-309, H5.1, H5.2
- [ ] T434 `app-update.yml`: disparo manual no `main`; só publica se o CI estiver verde e o `runtime-version.txt` do último APK for igual ao do commit _(escrito; falta actionlint e o ensaio da T435)_
  - Teste: `workflow lint` e ensaio em T435
  - Cobre: RF-304, RF-305, RF-308, H3.4, H5.2
- [ ] T435 Ensaio: uma release e uma correção de teste; conferir o `runtimeVersion` gerado no GitHub, o nome do campo do link do APK e se o Android exige `expo-system-ui` para seguir o tema; reverter a correção
  - Teste: release criada com APK baixável; correção publicada e revertida pelo comando do guia
  - Cobre: RF-301, RF-305, H5.4
- [ ] T436 **[Autor]** Depois do primeiro build, baixar a cópia da chave de assinatura e guardá-la fora do EAS (gerenciador de senhas)
  - Teste: um build com a cópia atualiza o app já instalado (ensaio de recuperação)
  - Cobre: RNF-302, RNF-303, H5.5

## Fase 4 — Dados preservados (H4)

- [ ] T440 Dados gravados pela 0.1.0 (áreas, sequência, salvos, quiz, lembrete) continuam legíveis na 0.2.0
  - Teste: `localData.test.ts` — `reads_data_written_by_0_1_0` (já existe; ampliar se faltar algum dado)
  - Cobre: RF-307, H4.2

## Fase 5 — Documentação (H1, H5)

- [ ] T450 `docs/ops/instalar-app.md`: link, instalar fora da loja, liberar apps de origem desconhecida, identificador técnico da busca por correções
  - Teste: —
  - Cobre: RF-311, RNF-304, H1.5
- [ ] T451 `docs/ops/publicar-app.md`: criar conta e token, publicar versão, publicar correção, voltar uma correção, guardar e recuperar a chave
  - Teste: —
  - Cobre: RF-311, H5.4, H5.5
- [ ] T452 `CHANGELOG.md` com a seção 0.2.0 e o `README` apontando para os dois guias
  - Teste: `releaseCheck` aceita a tag `v0.2.0`
  - Cobre: RF-309

## Fase 6 — Aceitação no celular (RNF-306)

- [ ] T460 **[Autor]** Instalar pelo link num celular real e conferir H1 a H4 pelo roteiro de `publicar-app.md`: abrir sem o computador, offline, lembrete com o app fechado, correção aplicada na abertura seguinte, volta de uma correção, atualização do APK com dados preservados
  - Teste: roteiro manual marcado item a item
  - Cobre: RNF-306, H1, H2, H3, H4
- [ ] T461 **Marco**: só depois da T460, entregar o link a outra pessoa
  - Teste: —
  - Cobre: RNF-306
- [ ] T462 (acompanhamento, não bloqueia o encerramento) Usar o app instalado por 3 dias no dia a dia
  - Teste: —

## Fase final — Qualidade

- [ ] T490 `dev-code-review` e correções com `dev-review-fix`
- [ ] T491 `dev-security`: token e chave, permissões dos workflows, ambiente restrito, backup desligado e dados enviados na busca por correções
- [ ] T492 README, CHANGELOG e `.env.example` com `dev-docs`

## Histórico

| Data | Mudança | Motivo |
|---|---|---|
| 2026-12-18 | Criação | Plan 004 e spec aprovados; tasks geradas para o autor revisar |
