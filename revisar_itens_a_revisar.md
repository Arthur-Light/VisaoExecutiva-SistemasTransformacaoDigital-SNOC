# Como revisar os itens "A revisar"

Painel: **Estudo de Oportunidades de Shift-Left SNOC**
Arquivos usados: `scripts/taxonomia_regras.json` (regras) e `scripts/gabarito.csv` (correções)

---

## 1. O que é "A revisar"

Para cada chamado, o painel escolhe um motivo nesta ordem:

1. **Correção manual**: o chamado está no `gabarito.csv`.
2. **Regra aprovada**: uma palavra-chave do `taxonomia_regras.json` aparece no resumo ou na descrição, e o serviço do chamado é o serviço da regra.
3. **Catálogo**: a Atividade do Catálogo de Serviços é específica, ou seja, não é "Outros" nem "Dúvidas".
4. **A revisar**: nenhum dos critérios acima se aplicou.

Os itens "A revisar" são o trabalho da curadoria. Quando o volume deles cai, é sinal de que a classificação está aprendendo.

---

## 2. Rotina semanal (cerca de 30 minutos)

### Passo 1: Separar os itens
1. Abra o painel e deixe **Chamados únicos** marcado.
2. Em **Origem da classificação**, marque **A revisar**.
3. Os motivos aparecem como `A revisar · nome do serviço`. Comece pelo serviço com **mais chamados**.

### Passo 2: Exportar a lista
1. Vá na aba **Explorador** e clique em **Exportar CSV**.
2. Abra o arquivo no Excel. As colunas Chave, Resumo, Serviço e Atividade são suficientes para decidir.

### Passo 3: Decidir para cada grupo

| Situação | O que fazer | Onde |
|---|---|---|
| Vários chamados com a **mesma expressão** no resumo, como "lote 41 travado" | **Criar ou ampliar uma regra** | `taxonomia_regras.json` |
| Um chamado **isolado** ou com resumo confuso | **Corrigir só o chamado** | `gabarito.csv` |
| O chamado não tem motivo claro nem lendo o ticket | Deixar como está e anotar para a revisão mensal | — |

Uma boa regra prática: se a mesma expressão aparece em **3 chamados ou mais**, vale a pena criar uma regra.

### Passo 4: Registrar

**A. Ampliar uma regra que já existe**, que é o caso mais comum. Inclua a expressão nova em `keywords`:
```json
{"id": "SAP_03", "motivo": "Monitorar lotes de faturamento/cálculo", "grupo": "Rotinas de carga e batch",
 "tier": "PI", "fit_snoc": 60, "sistema": "SAP",
 "keywords": ["lote 39", "lote batch", "erro de calculo", "lote 41 travado"]}
```

**B. Criar uma regra nova.** Copie uma regra parecida, troque o `id`, o `motivo` e as `keywords`, e cole no fim da lista `regras`. Não esqueça da vírgula entre as regras.

**C. Corrigir um chamado isolado.** Inclua uma linha no `gabarito.csv`:
```
TI-685368;Reset de senha e acesso aos portais;arthur;2026-12-03
```
Se você usar o nome exato de um motivo que já existe, o chamado herda o grupo e a recomendação desse motivo. Um nome novo aparece como "Não avaliado".

### Passo 5: Publicar
1. Se mexeu no `taxonomia_regras.json`, aumente a `versao` (por exemplo, de `1.2` para `1.3`) e atualize a `data_atualizacao`.
2. Faça o commit. A execução começa sozinha.
3. No log, confira a linha `Taxonomia v1.3 (...): N regras válidas ... avisos` e leia os avisos.
4. No painel, aperte **Ctrl + F5**. O rodapé deve mostrar a versão nova, e o total de "A revisar" deve ter caído.

---

## 3. Regras para escrever as regras

| Campo | Regra |
|---|---|
| `motivo` | Ação + objeto, com até 40 caracteres, entendível sem abrir o ticket. Não use "Outros" nem siglas soltas |
| `keywords` | Em minúsculas e sem acento. Prefira expressões de 2 ou 3 palavras ("troca de aprovador") em vez de palavras soltas ("aprovador"). Termos de até 4 letras só contam como palavra inteira |
| `tier` | `QW` = Quick Win, para o SNOC absorver · `PI` = Piloto de triagem · `ME` = Manter especialista |
| `fit_snoc` | De 0 a 100: quanto o SNOC consegue resolver sozinho |
| `sistema` | Um código da seção `sistemas`, como `OFS`, `SAP`, `SW`, `GDIS`, `LP`, `POR`, `FPW`, `WEB` ou `HEM`. Para um sistema novo, crie o código em `sistemas` com o nome e os serviços do catálogo |

Quando mais de uma regra serve para o mesmo chamado, vence a **palavra-chave mais longa**. Por isso, expressões específicas não brigam com palavras genéricas.

---

## 4. Se algo der errado

| Sintoma | Causa | Solução |
|---|---|---|
| A execução falha com "taxonomia_regras.json não é um JSON válido (... line X column Y ...)" | Vírgula faltando ou sobrando, ou aspas erradas | Corrija na linha indicada. Um validador como jsonlint.com ajuda. Enquanto isso, o site continua com a versão anterior |
| O log mostra "AVISO taxonomia XXX: regra ignorada" | A regra está sem motivo, sem palavras-chave, com sistema inexistente ou com id repetido | Corrija a regra indicada |
| O log mostra "AVISO gabarito linha N: ignorada" | A chave ou o motivo está inválido | Confira o formato `CHAVE;motivo;quem;data` |
| O rodapé mostra "regras embutidas" | O arquivo não chegou ao painel | Confira se ele está em `scripts/taxonomia_regras.json` |
| "A revisar" não caiu | A palavra-chave não aparece no texto, ou o serviço do chamado não está na regra | Confira o Serviço do chamado no CSV e os `servicos` do sistema |

---

## 5. Revisão mensal
- **Junte** motivos com poucos chamados, que tenham menos de 10 no mês.
- **Divida** motivos com mais de 15% do total.
- **Renomeie** motivos que geraram dúvida na leitura.
- **Reavalie** o `tier` e o `fit_snoc` dos motivos criados no mês.
- **Anote** no commit o que mudou, por exemplo: "v1.4: SAP_03 ampliada; novo POR_06".
