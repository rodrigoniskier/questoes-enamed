# Sistema Integrado de Gestão da Qualidade da Avaliação — arquitetura da Fase 1

Status: proposta para aprovação (09/12/2026). Nada deste documento está implementado.
Autorização do projeto: coordenação do curso. Contas locais do Django, sem login institucional.

## 1. Decisão

Criar **um app Django novo (`qualidade`) neste repositório**, publicado no mesmo PythonAnywhere, com os
dados de estudantes em **um segundo arquivo SQLite privado**. O app lê questões, pareceres e provas
geradas do banco existente; não altera o fluxo de elaboração de questões.

Por quê: o app `questoes` é público para professores e já tem 357 testes; o sistema novo é analítico, exige
perfis de acesso e lida com dados pessoais de estudantes. Um ambiente separado obrigaria a copiar ou expor
por API os dados que já estão aqui. Os módulos futuros (Plano de Desenvolvimento Docente, avaliação
programática, internato, inclusão) entram como subpacotes independentes.

Restrições práticas: cota de 512 MB (uso atual ~250 MB, ver `docs/OPERATIONS_2026_2.md`); SQLite; sem
Node no servidor; sem novas dependências sem necessidade demonstrada. Gráficos usam SVG/HTML gerados no
servidor ou JavaScript local já versionado, sem CDN.

## 2. Escopo

**Fase 1 (Prova Integrada 2026.2)**

1. Elaboração, revisão e composição: prazos, status, checklist NAPED, ajustes encaminhados.
2. Classificação das questões: dificuldade prevista, Bloom revisado, matriz curricular e de referência.
3. Importação do resultado da leitura óptica e psicometria clássica por questão.
4. Desempenho dos estudantes (faixas de acerto, por componente e por processo cognitivo).
5. Alinhamento curricular e blueprint (planejado × avaliado).
6. Painéis com filtros, tabelas e exportação CSV/XLSX.

**Fora da Fase 1:** painel NAPED × Plano de Desenvolvimento Docente, avaliação programática, internato,
inclusão, feedback e Plano de Melhoria. A estrutura de dados e de permissões já os prevê (seção 9).

## 3. Estrutura

```
qualidade/                 # app novo; migrações aditivas, nunca alteram questoes/pre_auditoria
  classificacao/           # Bloom, matriz, dificuldade prevista, checklist NAPED
  blueprint/               # cadastro e importação da matriz de avaliação
  resultados/              # importação, psicometria e desempenho (banco privado)
  paineis/                 # views, filtros, exportação
  importadores/            # leitura e validação de planilhas
```

Banco principal (`db.sqlite3`): tabelas de classificação, blueprint, prazos, indicadores agregados.
Banco privado (`private/resultados.sqlite3`, mesmo padrão de `ai-control.sqlite3`): estudantes e respostas
individuais. Um *database router* restringe as tabelas de `resultados` a esse arquivo.
Chaves estrangeiras não atravessam bancos: o banco privado guarda `questao_id` como inteiro, e a aplicação
valida a existência na importação.

## 4. Modelo de dados da Fase 1

Todo registro analítico carrega `semestre` para permitir comparação longitudinal.

**Banco principal**

| Modelo | Campos principais |
|---|---|
| `PrazoEnvio` | semestre, `uso_prova` (Integrada/Reposição), data-limite. Base de "enviadas após o prazo" com `Questao.enviada_em`. Questões antigas sem data ("Não registrada") ficam fora do cálculo e contadas à parte. |
| `NivelDificuldadePrevisto` | questão (1:1), nível informado pelo professor (5 faixas), data. Campo novo e opcional no formulário de submissão. |
| `CriterioChecklist` | código, grupo (técnico/pedagógico), texto, fonte (Manual UNIPÊ, INEP, NBME), versão, ativo. Catálogo versionado e editável pelo NAPED. |
| `AvaliacaoChecklist` | decisão (`DecisaoPreAuditoria`), critério, `atendido`. Só critérios **não atendidos** são marcados, como pedido. |
| `ObservacaoNaped` | decisão, texto livre. Visível apenas com a permissão NAPED. |
| `ClassificacaoQuestao` | questão (1:1), processo cognitivo (Lembrar…Criar), dimensão do conhecimento, justificativa da operação cognitiva exigida, fonte (`IA`/`HUMANO`), confirmado_por, confirmado_em, modelo/versão do prompt. |
| `MatrizReferencia` | descritores: competência, perfil do egresso, nível de atenção, eixo transversal, tarefa clínica, área de formação. Cadastro por semestre/versão. |
| `ClassificacaoMatriz` | questão, descritor, tipo; permite várias por questão (integração de saberes). |
| `Blueprint` / `BlueprintLinha` | importado da planilha de blueprint: período, disciplina, competência, objetivo, área, instrumento, Bloom, ciclo e **meta** (nº ou %). |
| `FaixaDificuldade` | limites parametrizáveis. Padrão: >95 extremamente fácil; >75–95 fácil; >50–75 média; 30–50 difícil; <30 extremamente difícil. A validação pelo NDE é registrada. |
| `ImportacaoRegistro` | recibo único durável: hash do arquivo, tipo, semestre, contagens, usuário, data, status. Impede reimportar o mesmo arquivo. |
| `IndicadorSemestre` | cache agregado de psicometria por questão e semestre (sem dados pessoais). |

**Banco privado**

| Modelo | Campos principais |
|---|---|
| `Estudante` | código pseudonimizado (HMAC da matrícula com chave do `.env`), matrícula, nome, período, turma. Matrícula e nome só aparecem com a permissão de identificação. |
| `ProvaAplicada` | semestre, `ProvaGerada` (id), tipo, data, nº de questões. |
| `RespostaQuestao` | prova aplicada, estudante, `questao_id`, posição, marcação (letra, branca ou inválida), correta (calculada no servidor com o gabarito do banco). |

O gabarito vem sempre de `Alternativa.eh_correta` no servidor, nunca do arquivo importado.

## 5. Importação de dados

Fonte: planilhas Excel do Drive do coordenador. Leitura óptica feita por assistente de IA, então **todo
arquivo é tratado como não confiável**.

Fluxo: envio → validação → **prévia** → confirmação → gravação atômica.

- Validação no servidor: formato e tamanho máximo, colunas obrigatórias, nº de questões igual ao da prova
  gerada, letras válidas para o tipo de questão, estudantes duplicados, matrículas desconhecidas, respostas
  fora do intervalo. Erros mostram linha e motivo; nada é gravado parcialmente.
- A prévia mostra totais (estudantes, respostas, brancas, inválidas) para conferência humana por amostra.
- A planilha original **não é armazenada**; guarda-se o hash no recibo. Isso poupa disco e reduz exposição.
- Reimportação do mesmo arquivo é bloqueada pelo recibo; corrigir dados exige substituição explícita,
  confirmada, que preserva o registro anterior marcado como substituído.
- Provas e gabaritos gerados fora do sistema: importar apenas o gabarito estruturado (código da prova,
  posição, letra, `questao_id`). O PDF é opcional, com limite de tamanho.

O formato exato das colunas depende de um arquivo de exemplo anonimizado ainda não recebido.

## 6. Psicometria

Por questão, no semestre e na prova: estudantes que fizeram a prova (N); que responderam (N válido);
acertos, erros, brancas e inválidas, cada uma com nº e %. Os dois denominadores (N e N válido) aparecem
rotulados para não haver ambiguidade. Índice de dificuldade clássico = acertos / N, classificado pela
`FaixaDificuldade` vigente.

Além do pedido, e por serem padrão em testes de saúde (NBME): índice de discriminação (extremos 27% e
correlação ponto-bisserial) e frequência por alternativa para detectar distratores que ninguém marca ou
que atraem os melhores estudantes. Questões anuladas ou com gabarito alterado após a aplicação precisam de
registro explícito e recálculo.

Limite real: com turmas pequenas as estimativas são instáveis. A tela mostra o N e sinaliza amostras
pequenas; a interpretação cabe ao NDE.

## 7. Classificação cognitiva (Bloom revisado)

A classificação não pode se basear no verbo do enunciado. Proposta:

1. Uma chamada de IA (Gemini, já integrado) recebe o item completo e devolve processo cognitivo,
   dimensão do conhecimento e uma justificativa da **operação necessária para resolver**. A saída é
   validada no servidor contra a lista fechada de categorias; resposta inválida não grava nada.
2. O NAPED confirma ou corrige. O registro guarda quem decidiu e se partiu da sugestão.
3. Chamadas são pagas: ocorrem sob demanda, em lote com confirmação, com limite pelo `ai_control` existente e **sem retry automático**.
4. Os testes usam IA simulada.

A classificação é apoio à decisão do NAPED; não é validação clínica nem substitui a revisão humana.

## 8. Controle de acesso e proteção de dados

Contas locais; grupos do Django:

| Grupo | Acesso |
|---|---|
| Coordenação | Tudo, inclusive administração de usuários e importações. |
| NAPED | Classificação, checklist e observações NAPED, painéis de itens e docentes. |
| PROAPE | Desempenho identificado dos estudantes, para encaminhamento. |
| Comissão de Qualidade, NDE, Colegiado | Painéis agregados, sem identificação de estudantes. |

- Telas gerais exibem apenas o código pseudonimizado; matrícula e nome exigem permissão específica.
- Cada acesso a dado identificado e cada exportação gera registro de auditoria (usuário, data, filtro).
- Sem dados pessoais em URLs ou logs. Exportações identificadas ficam restritas à Coordenação e PROAPE.
- O banco privado entra no backup do deploy; o `.gitignore` já exclui `private/`.
- Recomenda-se nota institucional curta sobre o tratamento dos dados dos estudantes (finalidade,
  quem acessa, prazo de guarda). A decisão sobre retenção é da coordenação; este sistema não é parecer
  jurídico.

## 9. Extensibilidade

Cada módulo futuro é um subpacote com seus modelos, permissões e telas. Os pontos de ligação previstos:
`Semestre` e `ComponenteCurricular` (já existentes), a matriz de referência e o blueprint, e um cadastro
de docentes (identificado por e-mail, já coletado em `Questao.professor_email`). O painel NAPED do
Plano de Desenvolvimento Docente cruzará não conformidades recorrentes do checklist com a participação
em ações formativas, usando esse cadastro. Nada disso é criado na Fase 1 além de manter as chaves
compatíveis.

## 10. Indicadores pedidos × fonte dos dados

| Indicador | Fonte |
|---|---|
| Questões enviadas após o prazo (Integrada e Reposição) | `Questao.enviada_em` × `PrazoEnvio` |
| % por dificuldade prevista | `NivelDificuldadePrevisto` |
| % aprovadas / com ajustes / precisa de revisão | `Questao.status` e decisões da pré-auditoria |
| % dos não aprovados com ajuste encaminhado pelo professor | reenvio após a decisão, a partir do histórico de alterações e das solicitações de correção; a regra exata será conferida contra `AlteracaoPreAuditoria` e `SolicitacaoCorrecao` antes de implementar |
| Critérios não atendidos | `AvaliacaoChecklist` |
| Bloom por período/componente, memorização × aplicação, evolução, Bloom × dificuldade observada | `ClassificacaoQuestao` × psicometria |
| Desempenho por processo cognitivo e por componente | `RespostaQuestao` × classificações |
| Distribuições por matriz, competência, nível de atenção, eixo, tarefa, integração de saberes | `ClassificacaoMatriz` |
| Cobertura curricular e blueprint | `BlueprintLinha` × questões classificadas |
| Tipo de questão | `Questao.tipo_questao` |

## 11. Testes e entrega

- Testes de comportamentos felizes e adversos: importação duplicada, planilha inválida, rollback em falha,
  isolamento entre bancos, permissões por perfil, recálculo de gabarito, IA simulada.
- Banco em memória e configuração isolada (`gerador_provas.test_settings`); nunca banco de produção.
- Lint, formatação, `makemigrations --check`, `pip-audit` e revisão visual responsiva, como na CI atual.
- Deploy pelo script existente: backup consistente, migrações aditivas, verificação de integridade.
  O banco privado ganha o mesmo backup e a mesma poda.
- Entrega em PRs pequenos: (1) app, permissões e banco privado; (2) prazos e indicadores de elaboração;
  (3) checklist NAPED; (4) classificação Bloom e matriz; (5) importador e psicometria; (6) blueprint e
  cobertura; (7) exportações.

## 12. Pendências e limites

Dependem da coordenação:

1. Arquivo de exemplo anonimizado do resultado da leitura óptica e do registro acadêmico.
2. Datas-limite oficiais de envio por tipo de prova em 2026.2.
3. Metas do blueprint (quantidade ou % por competência/área). A planilha recebida traz competências,
   objetivos, instrumento e Bloom por período, mas não as proporções esperadas de itens.
4. Lista oficial dos descritores da matriz de referência do ENAMED e do perfil do egresso.
5. Manual de Elaboração de Provas do UNIPÊ (2024), para fechar o checklist. Ele não veio no pacote.
6. Aprovação das faixas de dificuldade pelo NDE.

Limites reais: o catálogo inicial do checklist se baseará nas falhas técnicas do guia NBME (alternativas
longas ou complexas, dados numéricos inconsistentes, termos vagos, "nenhuma das anteriores", dicas ao
examinando experiente) e nos critérios dos guias INEP, até que o Manual do UNIPÊ seja incorporado. Os
guias INEP 2023 e a Portaria INEP nº 478/2025 ainda não foram analisados em detalhe; as DCNs 2025 e o PPC
não estavam no pacote. Este documento reduz risco, mas não promete ausência de defeitos, e as
classificações geradas não constituem validação clínica dos itens.
