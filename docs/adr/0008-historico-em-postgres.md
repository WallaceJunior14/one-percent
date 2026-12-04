# ADR 0008 — Histórico das publicações em Postgres gerenciado

- **Status**: Aceito
- **Data**: 2026-12-03

## Contexto

O pipeline publica o dia e esquece o que coletou, descartou e resumiu. Sem esse histórico, não dá para evitar cards repetidos (26% dos cards de 8 dias já tinham saído antes), reprocessar um dia, medir custo e falhas de fontes ou avaliar a qualidade dos resumos (spec 003). O histórico precisa de consultas, restrições, transações, exclusão real de dados vencidos e permissões diferentes para quem insere, quem migra e quem só lê (RNF-210), com custo de até US$ 1 por mês (RNF-201). O app não muda: continua lendo o conteúdo estático (ADR 0001).

## Decisão

**Postgres no Neon (plano gratuito)**, com acesso por SQLAlchemy Core 2 e psycopg 3, esquema versionado e reversível pelo Alembic, e três funções no banco sem senha no código:

| Função | Pode | Onde fica a credencial |
|---|---|---|
| `history_owner` | alterar o esquema | ambiente `production` do GitHub, com aprovação manual |
| `history_writer` | ler e inserir; não altera nem apaga | secret do workflow diário, só nos passos que usam |
| `history_reader` | ler | workflow de backup |

- Desenvolvimento e testes usam `postgres:18-alpine` em contêiner, a mesma versão principal da produção. O CI sobe o mesmo Postgres como service container, e a falta dele é falha.
- A retenção roda por uma função do banco que só apaga dados brutos vencidos, para que quem insere não ganhe permissão de apagar.
- O conteúdo do dia é guardado como texto, idêntico ao publicado, para que o hash continue valendo.
- Backup semanal com `pg_dump`, restauração conferida num Postgres temporário e criptografia com `age` (chave pública no CI; a privada fica com o autor), porque a restauração instantânea do Neon dura só 6 h.

## Alternativas consideradas

Preços e cotas consultados em 2026-12-03 nas páginas oficiais.

| Opção | Prós | Contras |
|---|---|---|
| **Neon Free** (escolhida) | 1 GB; não pausa por inatividade; 10 branches; o próximo plano não tem mensalidade mínima | restauração instantânea de só 6 h: exige backup próprio |
| Supabase Free | traz API e painel | 500 MB; pausa após 1 semana parado; sem backup; o próximo plano custa US$ 25/mês |
| Arquivos em repositório privado (1ª versão do plan) | US$ 0 | sem consultas, restrições nem exclusão real; exigiria pacote criptografado e índice próprio |
| SQLite hospedado (Turso, D1) | leve | menos portável e com menos controle de permissões |

## Consequências

- **Custo**: no pior caso, ~340 MB de dados brutos estáveis em 180 dias, mais ~200 MB por ano de dados permanentes. O plano gratuito dura cerca de 2 anos e meio; depois, o plano Launch custa perto de US$ 0,85/mês, dentro do teto. Ao atingir 1 GB, o plano gratuito bloqueia novas escritas e mantém as leituras, sem cobrança; um alerta sai aos 80%.
- **Positivas**: consultas, restrições e transações de verdade; permissões mínimas por função; padrão de mercado, então trocar de fornecedor é restaurar o backup e mudar o endereço.
- **Negativas**: uma conta e um serviço de terceiros a mais; o backup precisa ser mantido por nós; três credenciais para guardar.
- **Risco aceito**: o passo que processa conteúdo externo tem a credencial `history_writer`. Se vazar, permite ler conteúdo público e inserir linhas, mas não apagar o histórico.
- **Isolamento**: o histórico nunca impede a publicação (RNF-207); com o banco fora do ar, o dia sai normalmente e um alerta é emitido.
- **Dependências novas**: SQLAlchemy, psycopg (`binary`) e Alembic, todas no lock com hashes.
