# Spec 004 — App instalável

- **Status**: Aprovada (2026-12-04), com as propostas para as dúvidas
- **Criada em**: 2026-12-03
- **Origem**: fase 1 do [diagnóstico](../../docs/diagnostico-profissional.md)
- **Depende de**: [Spec 001](../001-mvp-feed-diario/spec.md). Não depende da spec 003.

## Contexto e problema

Hoje o app só abre dentro de um aplicativo de desenvolvimento, com o computador do autor ligado. Por isso:

1. **Não dá para usar o app no dia a dia** longe do computador, nem passá-lo a outra pessoa.
2. **Uma correção não tem como chegar ao celular.** O app já pede "Atualize o app" quando o conteúdo muda de formato, mas não há de onde atualizar.
3. **O app parece um exemplo**: o ícone é o do modelo inicial e não há tela de abertura própria.
4. **Não há versões**: nada registra qual código está em cada celular nem permite voltar a uma versão anterior.

O público está decidido (2026-12-03): **o autor e pessoas próximas**, sem loja de aplicativos.

## Objetivo

Ter um app que se instala a partir de um link, funciona sem o computador, tem identidade própria e recebe correções sem reinstalação, com custo mensal zero.

## Histórias de usuário

O "mantenedor" é o autor do projeto. O "leitor" é quem usa o app: o autor ou alguém próximo.

### H1 — Instalar e usar sem o computador (P1)

Como leitor, quero instalar o app por um link e usá-lo em qualquer lugar, para que ele faça parte da minha rotina.

**Critérios de aceite**
1. **Dado** um celular Android sem ferramentas de desenvolvimento, **quando** abro o link, baixo e instalo, **então** o app aparece na lista de aplicativos com o nome "1% ao Dia".
2. **Dado** o app instalado e o computador do mantenedor desligado, **quando** abro o app com internet, **então** vejo o conteúdo mais recente publicado.
3. **Dado** que o conteúdo já foi baixado, **quando** abro o app sem internet, **então** o feed e os salvos funcionam (RNF-002).
4. **Dado** um lembrete ativado e o app fechado, **quando** chega o horário, **então** a notificação aparece e, ao tocar nela, o app abre.
5. **Dado** um celular que bloqueia apps de fora da loja, **quando** sigo as instruções de instalação, **então** encontro um caminho gratuito para instalar.

### H2 — Identidade própria (P1)

Como leitor, quero reconhecer o app pelo ícone e pela abertura, para encontrá-lo e confiar nele.

**Critérios de aceite**
1. **Dado** o app instalado, **quando** olho a tela inicial e uma notificação dele, **então** vejo o ícone do 1% ao Dia, sem nenhuma imagem do modelo inicial.
2. **Dado** que o celular recorta os ícones (círculo, quadrado arredondado) ou usa ícones monocromáticos, **quando** olho o ícone, **então** o símbolo aparece inteiro e legível.
3. **Dado** o tema claro ou o escuro, **quando** abro o app, **então** a tela de abertura segue o tema e passa para o feed sem um clarão de outra cor.

### H3 — Receber correções sem reinstalar (P1)

Como leitor, quero que o app se atualize sozinho, para não precisar baixar e instalar a cada correção.

**Critérios de aceite**
1. **Dado** uma correção publicada que não exige reinstalação, **quando** abro o app com internet e o abro de novo depois, **então** a correção está aplicada.
2. **Dado** que estou lendo, **quando** uma correção termina de baixar, **então** a leitura não é interrompida; a correção vale na próxima abertura.
3. **Dado** que a verificação de correções falha ou estou sem internet, **quando** abro o app, **então** ele abre com a versão que já tem, sem aviso de erro.
4. **Dado** uma correção que não serve para a versão instalada, **quando** abro o app, **então** ela não é aplicada.
5. **Dado** uma correção que impede o app de abrir, **quando** o leitor o abre de novo, **então** o app volta à última versão que funcionava.

### H4 — Atualizar quando a reinstalação é necessária (P1)

Como leitor, quero saber onde baixar a versão nova e não perder nada ao instalá-la.

**Critérios de aceite**
1. **Dado** o aviso "Atualize o app", **quando** toco nele, **então** abre a página de download da versão mais recente.
2. **Dado** uma versão já instalada, **quando** instalo a seguinte por cima, **então** sequência, salvos, áreas, quiz e lembrete continuam iguais.

### H5 — Publicar uma versão com um processo repetível (P1)

Como mantenedor, quero publicar versões sempre do mesmo jeito, para saber o que está em cada celular e não distribuir código quebrado.

**Critérios de aceite**
1. **Dado** uma versão marcada para publicação, **quando** os testes passam, **então** a página de download recebe o arquivo de instalação, o número da versão e as mudanças dela.
2. **Dado** que algum teste falha, **quando** tento publicar uma versão ou uma correção, **então** nada é publicado.
3. **Dado** que a marca da versão, o número no app e as notas de mudança não coincidem, **quando** tento publicar, **então** a publicação para e informa a diferença.
4. **Dado** uma correção ruim já publicada, **quando** sigo o guia de publicação, **então** consigo voltar à anterior sem que os leitores reinstalem o app.
5. **Dado** que perdi o acesso ao serviço que gera o app, **quando** uso a cópia guardada da chave de assinatura, **então** ainda consigo gerar uma versão que atualiza o app já instalado.

### H6 — Saber qual versão está instalada (P2)

Como leitor, quero ver a versão do app, para informá-la ao relatar um problema.

**Critérios de aceite**
1. **Dado** o app aberto, **quando** vou à tela de progresso, **então** vejo o número da versão e a identificação da correção aplicada, se houver.

## Requisitos funcionais

- **RF-301**: O app deve ser distribuído como arquivo de instalação para Android, por um link público e estável que leve sempre à versão mais recente.
- **RF-302**: O app instalado deve funcionar sem o computador do mantenedor e sem outro aplicativo.
- **RF-303**: Ícone, ícone de notificação e tela de abertura devem ser próprios do projeto.
- **RF-304**: O app deve procurar correções ao abrir, baixá-las em segundo plano e aplicá-las na abertura seguinte.
- **RF-305**: Uma correção só deve ser aplicada às versões instaladas compatíveis com ela.
- **RF-306**: O aviso de versão desatualizada deve levar à página de download.
- **RF-307**: A instalação de uma versão sobre outra deve preservar os dados locais.
- **RF-308**: Versões e correções só devem ser publicadas depois de todos os testes passarem.
- **RF-309**: Cada versão publicada deve ter número único, marca no código correspondente e notas de mudança.
- **RF-310**: O app deve mostrar a versão instalada e a correção aplicada.
- **RF-311**: O projeto deve ter um guia de instalação para o leitor e um guia de publicação para o mantenedor, que inclua voltar uma correção e recuperar a chave.
- **RF-312**: O repositório deve declarar os termos de uso do código.

## Requisitos não funcionais

- **RNF-301** (Custo): US$ 0 por mês, dentro dos planos gratuitos. Atingir um limite gratuito deve impedir novas publicações, nunca gerar cobrança.
- **RNF-302** (Continuidade): a identidade do app e a chave de assinatura não mudam depois da primeira versão distribuída.
- **RNF-303** (Segurança): a chave de assinatura e as credenciais de publicação nunca entram no repositório; a cópia da chave fica fora do serviço que gera o app.
- **RNF-304** (Privacidade): a busca por correções não envia preferências, histórico nem dados pessoais. Qualquer identificador técnico que o serviço exija deve constar no guia de instalação.
- **RNF-305** (Desempenho): a busca por correções não atrasa a abertura; o limite de 2 segundos da spec 001 (RNF-003) continua valendo.
- **RNF-306** (Verificação): H1 a H4 devem ser conferidas num celular real antes de a primeira versão ser entregue a outra pessoa.

## Fora de escopo

- Loja de aplicativos e iPhone.
- Redesenho das telas, aviso automático de erros e teste de ponta a ponta automatizado (spec 006).
- Fontes e qualidade dos cards (spec 005).
- Domínio próprio e troca de hospedagem do conteúdo.
- Sincronização entre celulares.

## Decisões

Aprovadas pelo autor em 2026-12-04:

1. **Histórico do Expo Go**: recomeçar do zero. Não haverá exportação nem importação.
2. **Identidade do app**: `dev.onepercent.app` é definitiva.
3. **Termos de uso do código**: todos os direitos reservados.
4. **Ícone**: o autor escolhe entre 2 ou 3 opções simples, feitas a partir de "1%" e das cores do app, antes da implementação da H2.

## Histórico

| Data | Mudança | Motivo |
|---|---|---|
| 2026-12-03 | Criação | Fase 1 do diagnóstico |
| 2026-12-04 | Aprovação; dúvidas viram decisões | Aprovada pelo autor com as propostas |
