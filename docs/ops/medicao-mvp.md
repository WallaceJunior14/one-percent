# Medição das métricas de sucesso do MVP (T123)

Período sugerido: **14 dias seguidos** a partir do primeiro dia de uso diário do app no celular (marco T095). As metas estão na [spec 001](../../specs/001-mvp-feed-diario/spec.md#métricas-de-sucesso).

## De onde vem cada número

| Métrica | Meta | Como medir |
|---|---|---|
| Dias concluídos | ≥ 12 de 14 | Marcar na tabela abaixo se tocou em "Concluir o dia". O Perfil mostra a sequência atual e a maior |
| Tempo diário no app | 8 a 15 min | Android → Configurações → **Bem-estar digital** → tempo do Expo Go (ou do app instalado) no dia |
| Redução em Shorts/redes | ≥ 20 min/dia | No Bem-estar digital, anotar o tempo de YouTube e redes sociais na semana **anterior** ao início (linha de base) e em cada dia do período |
| Qualidade dos cards | ≤ 1 impreciso em 10 | Uma vez por semana, pegar 10 cards variados com `history sample`, ler a fonte original e registrar cada um com `history review` (veja "Amostra semanal de qualidade") |

## Linha de base (semana antes do início)

| Métrica | Valor |
|---|---|
| Média diária de YouTube + redes sociais | |

## Registro diário

| Dia | Concluiu? | Tempo no app (min) | YouTube + redes (min) | Observações |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
| 5 | | | | |
| 6 | | | | |
| 7 | | | | |
| 8 | | | | |
| 9 | | | | |
| 10 | | | | |
| 11 | | | | |
| 12 | | | | |
| 13 | | | | |
| 14 | | | | |

## Amostra semanal de qualidade

**A partir da spec 003 o registro é feito no histórico**, não na tabela abaixo (que fica como registro do período do MVP). Uma vez por semana, na pasta `pipeline` e com `HISTORY_DATABASE_URL` apontando para o banco com a credencial `history_writer` ([detalhes](historico.md#reprocessar-republicar-e-avaliar-t360-a-t363)):

```powershell
.venv\Scripts\python.exe -m one_percent history sample                     # 10 cards variados, ainda sem avaliação
.venv\Scripts\python.exe -m one_percent history review ID --verdict accurate
.venv\Scripts\python.exe -m one_percent history review ID --verdict inaccurate --note "o resumo diz X, a fonte diz Y"
.venv\Scripts\python.exe -m one_percent history review --report            # taxa por semana e por modelo
```

A meta (≤ 1 impreciso em 10) vale para a taxa de cada semana no relatório.

Tabela do período do MVP:

| Semana | Cards conferidos | Imprecisos | Quais (id ou título) e o problema |
|---|---|---|---|
| 1 | 10 | | |
| 2 | 10 | | |

## Ao final

Comparar com as metas e registrar a conclusão na spec (seção Histórico). Ajustes de produto viram uma nova spec ou uma mudança registrada na 001.
