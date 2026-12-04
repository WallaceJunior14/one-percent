# Diagnóstico: o que separa o projeto de um produto profissional

Data: 2026-12-03. Banco, backup e custo do pipeline ficam de fora: já estão na [spec 003](../specs/003-historico-de-publicacoes/plan.md).

## Conclusão

A engenharia já é sólida: specs, testes, CI, dependências travadas e publicação diária estável. A impressão de "amador" vem do que o leitor vê:

1. **O app não está instalado.** Ele abre pelo Expo Go, a partir de um servidor no computador, e usa o ícone de exemplo do Expo.
2. **O feed traz itens que não ensinam nada.** Em 5 dos últimos 8 dias havia resultado de loteria ou promoção de loja entre os 15 cards.
3. **Os cards admitem que não sabem.** Metade das notícias diz que "o texto não detalha" algo.

Dá para corrigir tudo **sem aumentar o custo fixo mensal**. O único efeito previsto é um pequeno aumento no custo do LLM na fase 2. A Play Store é opcional e custa US$ 25, uma única vez.

## Ordem recomendada

| Fase | Futura spec | Resultado | Esforço | Custo mensal |
|---|---|---|---|---|
| 1 | **004: app instalável** | App com ícone próprio, sem depender do computador, com versões e atualizações | 2 a 4 dias | US$ 0 |
| 2 | **005: conteúdo confiável** | Feed sem loteria nem promoção, cards completos, fontes com uso permitido | 3 a 5 dias | centavos (LLM) |
| 3 | **006: robustez e experiência** | Abertura imediata, erros avisados, teste de ponta a ponta | 4 a 6 dias | US$ 0 |

A fase 1 vem primeiro porque as correções do app só chegam ao celular de forma confiável com um build próprio. A fase 2 não depende dela e pode andar em paralelo. Os prazos são estimativas.

## Como foi avaliado

- **Conteúdo**: os 8 dias publicados de 26/11 a 03/12 (802 cards: 457 artigos e 345 notícias). O feed de 15 cards foi montado com o `composeFeed` do app e todas as áreas escolhidas.
- **Telas**: componentes reais do app com o conteúdo de 03/12, desenhados num navegador em tema claro, escuro e fonte 2x. **Não houve teste em celular**: animações, leitor de tela e barras do Android ainda precisam ser conferidos num aparelho.
- **Preços e termos**: páginas oficiais consultadas em 2026-12-03. O que não abriu está marcado como "não confirmado".

Esforço: **P** = até meio dia, **M** = 1 a 2 dias, **G** = 3 dias ou mais. Impacto: o efeito para quem usa o app.

## Fase 1: app instalável (spec 004)

| # | Lacuna | Evidência | Impacto | Esforço | Custo/mês |
|---|---|---|---|---|---|
| 1.1 | O app depende do Expo Go e do servidor de desenvolvimento | `README.md:46`; não existe `app/eas.json`. A spec 001 (linha 161) previa instalação direta no celular | Alto | M | US$ 0 |
| 1.2 | Ícone de exemplo do Expo e nenhuma tela de abertura configurada | `app/assets/icon.png` mostra o "A" azul com linhas de construção; `app/app.json` não usa o `splash-icon.png` | Alto | P | US$ 0 |
| 1.3 | Sem canal de atualização | `expo-updates` não está em `app/package.json`. O app pede "Atualize o app" (`pt-BR.ts:50`), mas não há de onde atualizar | Alto | P | US$ 0 |
| 1.4 | Sem processo de release | Nenhuma tag nem release no GitHub, embora o `CHANGELOG.md` registre a 0.1.0; `main` sem proteção; o CI não gera o app | Médio | M | US$ 0 |
| 1.5 | Repositório público sem licença | `README.md`, seção Licença: "A definir" | Baixo | P | US$ 0 |

**Como fazer com menor gasto**

- **Build**: EAS no plano gratuito, gerando um APK. O plano inclui até 15 builds Android; os limites são renovados por mês ([preços](https://expo.dev/pricing), [planos](https://docs.expo.dev/billing/plans/)).
- **Distribuição**: APK anexado a uma release do GitHub.
- **Atualizações**: EAS Update gratuito, até 1.000 usuários por mês. Ele troca textos, telas e imagens; mudança nativa, de permissão ou de SDK exige novo APK ([documentação](https://docs.expo.dev/eas-update/introduction/)).
- **Release**: tag de versão → testes → build → APK e notas do CHANGELOG na release.

**Cuidados antes do primeiro APK**

- **Assinatura**: guardar uma cópia da chave fora do EAS. Sem ela, não dá para atualizar o app instalado.
- **Identificador**: confirmar `dev.onepercent.app` (`app.json:20`). Mudar depois cria outro app.
- **Dados locais**: sequência, salvos e preferências ficam no Expo Go e não passam para o app novo. Decidir entre recomeçar ou criar uma exportação.
- **Verificação de desenvolvedor do Android**: começou em 30/09/2026, com o Brasil na primeira leva segundo o [blog do Android](https://android-developers.googleblog.com/2026/06/android-developer-verification.html) (a [ajuda do console](https://support.google.com/android-developer-console/answer/16561738) não lista o Brasil). A instalação por ADB continua liberada. Para familiares e amigos, há a [conta de distribuição limitada](https://support.google.com/android-developer-console/answer/17131204): gratuita e sem documento. O limite é de 50 aparelhos nessa página e de 20 em outras duas do Google.

## Fase 2: conteúdo confiável (spec 005)

| # | Lacuna | Evidência | Impacto | Esforço | Custo/mês |
|---|---|---|---|---|---|
| 2.1 | Loteria e promoções viram cards | 25 cards em 8 dias, 8 deles no feed. Em 03/12, "Dia de Sorte: resultado do concurso 1362" foi o 4º card. O ranking só considera recência, fonte, cobertura e popularidade (`ranking.py:18`) | Alto | M | centavos |
| 2.2 | Notícias sem informação suficiente | 171 de 345 resumos (50%) dizem que o texto não traz ou não detalha algo. O pipeline aceita itens quase sem texto (`anthropic.py:128`) | Alto | M | centavos |
| 2.3 | "Limitações" do artigo fala do resumo, não do estudo | Cerca de 3 em cada 4 artigos começam com algo como "O resumo não detalha…"; o prompt pede essa resposta (`anthropic.py:51`) | Alto | P | US$ 0 |
| 2.4 | Títulos técnicos demais | "A tokenização não está na classe APX". O prompt manda traduzir o título, não explicá-lo (`anthropic.py:61`) | Alto | P | US$ 0 |
| 2.5 | Quiz previsível | A resposta certa é a alternativa mais longa em 547 de 802 perguntas (68%; ao acaso, seriam 25%) | Médio | P | US$ 0 |
| 2.6 | Assunto repetido no mesmo dia | Em 26/11, a mesma notícia do CMN saiu em Economia e em Finanças; a comparação só ocorre dentro da subárea (`dedupe.py:48`) | Médio | P | US$ 0 |
| 2.7 | Área errada | Em 03/12, uma notícia sobre o papa saiu em Economia e um remédio para vitiligo em Nutrição: sem palavra-chave, vale a subárea padrão da fonte (`areas.yaml:101`) | Médio | M | centavos |
| 2.8 | O app não informa que os textos são gerados por IA | Nenhum texto em `pt-BR.ts` diz isso, inclusive em cards de saúde e finanças; não há como avisar um erro | Alto | P | US$ 0 |
| 2.9 | Uso das fontes não verificado | `docs/sources.md:44`; ver abaixo | Alto se divulgado | M | US$ 0 |

**Como fazer com menor gasto**: o LLM já lê cada item. Basta pedir também a área correta e se vale publicar, e descartar o que não ensina. Um filtro por palavras e endereços elimina loteria e ofertas antes do LLM. Meta já definida no projeto: no máximo 1 card impreciso em 10 (`docs/ops/medicao-mvp.md`).

### Direitos de uso das fontes

O `docs/sources.md` trata o uso como pessoal, mas os resumos **já são públicos** no GitHub Pages. Este quadro é uma leitura dos termos, não um parecer jurídico.

| Fonte | Cards em 8 dias | O que os termos dizem | Recomendação |
|---|---|---|---|
| arXiv e Hugging Face Papers | parte dos 457 artigos | Metadados do arXiv em CC0, inclusive para uso comercial; não sugerir endosso ([termos](https://info.arxiv.org/help/api/tou.html)) | Manter |
| bioRxiv e medRxiv | parte dos 457 artigos | Acesso por API permitido; derivados seguem a licença de cada artigo ([medRxiv](https://www.medrxiv.org/tdm)). O pipeline ignora o campo `license` | Manter; ler e guardar a licença |
| Agência Brasil | 89 | Reprodução jornalística com crédito; uso comercial exige contato ([política](https://agenciabrasil.ebc.com.br/sobre)) | Manter com crédito |
| ScienceDaily | 25 | RSS liberado, inclusive comercial, com crédito e link; proíbe modificar o texto do feed ([termos](https://www.sciencedaily.com/terms.htm)) | Manter; confirmar se resumo próprio é aceito |
| TechCrunch | 28 | RSS para leitores de notícias, sem modificar o conteúdo ([RSS](https://techcrunch.com/rss-terms-of-use/)); o site é para uso pessoal não comercial | Pedir autorização antes de divulgar |
| Medical Xpress | 54 | Feed gratuito, sem alteração ([feeds](https://medicalxpress.com/feeds/)); os termos gerais proíbem derivados fora do uso pessoal e o uso para treinar ou aprimorar LLMs ([termos](https://sciencex.com/help/terms/)) | **Substituir** ou pedir autorização |
| Agência Fiocruz | 1 | O rodapé indica CC BY-NC-ND, que não permite obra derivada ([site](https://agencia.fiocruz.br/)) | **Remover** ou pedir autorização |
| InfoMoney | 56 | "Todos os direitos reservados"; sem página de termos no rodapé | Pedir autorização antes de divulgar |
| Tecnoblog, Money Times, Ars Technica, Drauzio Varella | 47, 25, 15 e 5 | Não confirmado: as páginas não abriram | Ler à mão antes de divulgar |

## Fase 3: robustez e experiência (spec 006)

| # | Lacuna | Evidência | Impacto | Esforço | Custo/mês |
|---|---|---|---|---|---|
| 3.1 | Abertura presa à rede | Com conteúdo de mais de 24 h, o app espera o download antes de mostrar o que já tem (`resolveContent.ts`), e a busca não tem limite de tempo (`contentApi.ts:31`) | Alto | P | US$ 0 |
| 3.2 | O feed recomeça ao voltar de outra tela | Cada retorno recria o feed (`app/src/app/index.tsx:11`): perde a posição e zera "x de 15 vistos" | Alto | P | US$ 0 |
| 3.3 | Falha inesperada pode deixar o feed carregando para sempre | `loadView(...).then(...)` não trata erro (`DailyFeed.tsx:118`) | Médio | P | US$ 0 |
| 3.4 | Data do artigo um dia antes | Publicado em 02/12 à meia-noite UTC, aparece como "1 de dez." (`dates.ts:11`); afeta 160 dos 457 artigos | Médio | P | US$ 0 |
| 3.5 | Nenhum erro do app chega ao autor | Só `console.warn` (`resolveContent.ts:40` e `:134`) | Alto com mais usuários | M | US$ 0 |
| 3.6 | Ninguém é avisado se o conteúdo do dia não sair | O workflow não confere o arquivo público; o cron-job.org só sabe se o disparo foi aceito | Alto | P | US$ 0 |
| 3.7 | Sem teste de ponta a ponta do app | O CI roda Jest, sem abrir o app (`ci.yml:52-56`). O pipeline já tem o seu (`test_pipeline_e2e.py`) | Médio | M | US$ 0 |
| 3.8 | Navegação e identidade genéricas | O feed não mostra nome nem data; três botões de texto fazem o papel de menu (`FeedScreen.tsx:105-119`). Os stories repetem os títulos dos cards (`day.py:58`) | Médio | M | US$ 0 |
| 3.9 | "Por que importa" é a última seção do artigo | `PaperDetail.tsx:37`, depois de método, resultado e limitações | Médio | P | US$ 0 |
| 3.10 | Stories avançam a cada 5 s, sem pausa | `StoryViewer.tsx:8` e `:37`; prejudica quem lê devagar ou usa leitor de tela | Médio | P | US$ 0 |
| 3.11 | Margens fixas em vez da área segura do aparelho | `FeedScreen.tsx:194` e outras 3 telas; pode haver sobreposição com as barras do Android (conferir no celular) | Baixo | P | US$ 0 |

**O que já está bom**: contraste nos dois temas, fonte 2x sem quebra nas telas testadas (feed e detalhe), rótulos para leitor de tela, e mensagens próprias para falta de internet, conteúdo atrasado e lista vazia.

**Como fazer com menor gasto**

- **Erros e aviso de atraso**: Sentry gratuito, com 1 usuário, 5.000 erros e 1 monitor de rotina ([preços](https://sentry.io/pricing/)). Um só serviço cobre 3.5 e 3.6. Para respeitar o RNF-004, não enviar IP nem dados pessoais. O monitor deve receber o sinal do job `confirm` da spec 003, que já lerá o conteúdo público.
- **Ponta a ponta**: um fluxo em [Maestro](https://docs.maestro.dev/) (código aberto): escolher áreas → ler → concluir → quiz. Primeiro no celular, antes de cada release; depois no CI, que é gratuito em [repositório público](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

## O que não fazer agora

| Item | Motivo | Custo se mudar de ideia |
|---|---|---|
| **Play Store** | Conta pessoal nova exige [12 testadores por 14 dias](https://support.google.com/googleplay/android-developer/answer/14151465), além de [política de privacidade](https://support.google.com/googleplay/android-developer/answer/9859455). Só faz sentido depois de resolver as fontes (2.9) | [US$ 25, uma vez](https://support.google.com/googleplay/android-developer/answer/6112435) |
| **Trocar a hospedagem** | O GitHub Pages atende: o limite sugerido é de [100 GB por mês](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits), e o arquivo diário tem 190 KB. Isso comporta cerca de 17 mil leitores diários. Revisar se o app virar negócio: o Pages não é para isso | — |
| **Domínio próprio** | Não muda nada para o leitor. Antes de divulgar o APK, vale decidir: o endereço fica gravado no app (`app.json:31`) | Cerca de R$ 40 por ano por um `.com.br` (valor não confirmado na página oficial) |
| **iOS** | Fora do escopo da spec 001 | — |

## Decisões do autor

1. **Quem vai usar o app?** Decidido em 2026-12-03: **só o autor e pessoas próximas**. Com isso:
   - A Play Store fica fora do plano.
   - O APK vai direto para os aparelhos. Se o Android bloquear a instalação, usar a conta de distribuição limitada, gratuita.
   - Em 2.9, basta tirar Fiocruz e Medical Xpress por enquanto, porque os resumos continuam públicos no GitHub Pages. As autorizações das outras fontes só são necessárias se o app for divulgado.
2. **Pode perder o histórico atual do Expo Go?** Decidido em 2026-12-04: **sim**, o app instalado recomeça do zero ([spec 004](../specs/004-app-instalavel/spec.md)).
