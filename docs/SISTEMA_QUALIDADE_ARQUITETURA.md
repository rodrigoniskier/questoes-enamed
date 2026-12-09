# Sistema Integrado de Gestão da Qualidade da Avaliação — arquitetura da Fase 1

Status: proposta para aprovação (revisada em 09/12/2026 após análise do Manual de Elaboração de Provas
2024, da minuta de orientações 2026.2, das planilhas de leitura óptica, da Resolução CNE/CES nº 3/2025, do
Edital Enamed nº 71/2026 e da Portaria Inep nº 478/2025). Nada está implementado.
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
| `PrazoEnvio` | semestre, `uso_prova` (Integrada/Reposição/Reenvio), data-limite. Base de "enviadas após o prazo" com `Questao.enviada_em`. Para 2026.2 a minuta fixa: envio 19/10, análise NAPED até 30/10, reenvio 06/11, reposição 09/11. Questões antigas sem data ("Não registrada") ficam fora do cálculo e contadas à parte. |
| `DadosElaborador` (decisão PR 2: implementado como quatro campos opcionais direto em `Questao`, sem tabela 1:1, por ser mais simples e atômico) | `tema`, nível de dificuldade previsto (5 níveis do Manual), Bloom segundo o elaborador, referencial indicado aos estudantes. São os campos que o Manual (item 3.4) já exige na entrega do item e que a plataforma de submissão ainda não coleta. Entram como campos novos, aditivos, no formulário. |
| `CriterioChecklist` | código, aplica-se a (todos/resposta única/múltipla/asserção-razão), grupo (técnico/pedagógico), texto, fonte, versão, ativo. Catálogo versionado e editável pelo NAPED; carga inicial na seção 7. |
| `AvaliacaoChecklist` | decisão (`DecisaoPreAuditoria`), critério, `atendido`. Só critérios **não atendidos** são marcados, como pedido. |
| `ObservacaoNaped` | decisão, texto livre. Visível apenas com a permissão NAPED. |
| `ClassificacaoQuestao` | questão (1:1), processo cognitivo (Lembrar…Criar), dimensão do conhecimento, justificativa da operação cognitiva exigida, fonte (`IA`/`HUMANO`), confirmado_por, confirmado_em, modelo/versão do prompt. O Bloom do elaborador (`DadosElaborador`) fica separado, para medir a concordância entre elaborador e NAPED. |
| `MatrizReferencia` | descritores por tipo, com versão e fonte. Carga inicial da **Portaria Inep nº 478/2025**: 7 áreas de formação (art. 3º: Clínica Médica, Cirurgia Geral, Ginecologia e Obstetrícia, Pediatria, Medicina da Família e Comunidade, Saúde Mental, Saúde Coletiva), 7 itens do perfil (art. 5º), 15 competências (art. 6º), 6 redes/cenários (art. 7º) e 21 conteúdos (art. 8º); mais as 27 competências das DCN 2025 (art. 8º da Resolução CNE/CES 3/2025) para o alinhamento ao PPC. Também aceita eixo transversal e tarefa clínica, que a Portaria não lista e a coordenação define. |
| `ClassificacaoMatriz` | questão, descritor, tipo; permite várias por questão (integração de saberes). |
| `Blueprint` / `BlueprintLinha` | importado da planilha de blueprint: período, disciplina, competência, objetivo, área, instrumento, Bloom, ciclo. |
| `MetaComponente` | semestre, período/turma, componente, nº de questões previsto. Na Fase 1 vem do Quadro 1 da minuta (e de `questoes/data/grade_2026_2.json`, que já traz as metas por componente). |
| `MetaBlueprint` | **parâmetro definido pelo usuário antes da análise**: semestre, dimensão (competência, área, processo de Bloom, nível de atenção, eixo, dificuldade, tipo de questão), categoria e proporção ou número esperado. Sem meta cadastrada, o painel mostra só o avaliado e a mensagem "meta não definida", sem inventar comparação. Padrão de dificuldade: composição do Manual. |
| `EncomendaItem` | matriz de encomenda do Manual (Apêndice A): tema, elemento do item, sugestão de construção, tipo, nível de dificuldade, professor, referencial. Opcional; permite comparar o encomendado com o item recebido. |
| `FaixaDificuldade` | limites parametrizáveis, **definidos pelo usuário em uma etapa de configuração antes de gerar a análise** (ver seção 6). Valor sugerido, ainda não validado pelo NDE: >95 extremamente fácil; >75–95 fácil; >50–75 média; 30–50 difícil; <30 extremamente difícil. Versionada, com status (proposta/validada pelo NDE), quem alterou e quando. Também guarda a **composição-alvo do Manual** (50% média, 20% fáceis, 20% difíceis, 5% extremamente difíceis, 5% extremamente fáceis) para comparar planejado, previsto pelo professor e observado. |
| `ImportacaoRegistro` | recibo único durável: hash do arquivo, tipo, semestre, contagens, usuário, data, status. Impede reimportar o mesmo arquivo. |
| `IndicadorSemestre` | cache agregado de psicometria por questão e semestre (sem dados pessoais). |

**Banco privado**

| Modelo | Campos principais |
|---|---|
| `Estudante` | código pseudonimizado (HMAC da matrícula com a chave `QUALIDADE_PSEUDONIMO_KEY` do `.env`), matrícula (RGM) e nome. Período e turma mudam a cada semestre e ficam nos registros de prova aplicada, não no cadastro. Matrícula e nome só aparecem com a permissão de identificação. Implementado no PR 1. **CPF não é importado nem guardado**: o RGM identifica o estudante, e minimizar dados reduz o risco. |
| `ProvaAplicada` | semestre, `ProvaGerada` (id), código do gabarito, turma, tipo, data, nº de questões. |
| `AnulacaoQuestao` | prova aplicada, posição, `questao_id`, motivo, decisão (quem/quando). Preenchida **antes da análise** (etapa obrigatória, seção 5). As anuladas saem da psicometria e entram no cálculo da nota conforme a regra institucional. |
| `ResultadoManual` | prova aplicada, estudante (ou nome não resolvido), turma, nota, origem (`DESBLOQUEADO`, `REPOSICAO`), observação, conferido_por. Para provas corrigidas manualmente: só a nota, sem respostas por questão. Entram na distribuição de notas, **nunca** na psicometria dos itens. |
| `RespostaQuestao` | prova aplicada, estudante, `questao_id`, posição, marcação (letra ou branca; "inválida" apenas se a fonte a distinguir, ver seção 12), correta (calculada no servidor com o gabarito do banco). |

O gabarito vem sempre de `Alternativa.eh_correta` no servidor, nunca do arquivo importado.

## 5. Importação de dados

Fonte: planilhas Excel do Drive do coordenador. Leitura óptica feita por assistente de IA, então **todo
arquivo é tratado como não confiável**.

Fluxo: envio → validação → **pré-análise** → **prévia** → confirmação → gravação atômica.

A **pré-análise** é uma etapa obrigatória por prova aplicada, antes de qualquer cálculo: o usuário informa
as questões anuladas (com motivo) ou confirma "nenhuma anulada". Para 2026.2 o sistema sugere a lista lendo
o cabeçalho das planilhas (por exemplo, Q37, Q38, Q41 e Q45 no 4º período), mas só valida após confirmação
humana. A análise não é liberada enquanto a etapa estiver pendente.

- Validação no servidor: formato e tamanho máximo, colunas obrigatórias, nº de questões igual ao da prova
  gerada, letras válidas para o tipo de questão, estudantes duplicados, matrículas desconhecidas, respostas
  fora do intervalo. Erros mostram linha e motivo; nada é gravado parcialmente.
- A prévia mostra totais (estudantes, respostas, brancas, inválidas) para conferência humana por amostra.
- A planilha original **não é armazenada**; guarda-se o hash no recibo. Isso poupa disco e reduz exposição.
- Reimportação do mesmo arquivo é bloqueada pelo recibo; corrigir dados exige substituição explícita,
  confirmada, que preserva o registro anterior marcado como substituído.
- Provas e gabaritos gerados fora do sistema: importar apenas o gabarito estruturado (código da prova,
  posição, letra, `questao_id`). O PDF é opcional, com limite de tamanho.

**Formato real (planilhas de 2026.2 no Drive).** Há uma planilha por turma (P2A a P8D, mais "Desblocados"),
cada uma com duas abas:

- `Correção`: uma linha por cartão (página do PDF, nome, turma, RGM, CPF, marcadas, em branco, acertos,
  incorretas, valor por questão, nota, observações, código do cartão, turma no cabeçalho, anuladas com marca,
  questões no cálculo). O cabeçalho informa as anuladas oficiais e a regra: nota = 3,0 × acertos ÷ questões
  no cálculo, com as anuladas contadas como acerto mesmo em branco e os demais brancos fora do denominador.
- `Respostas`: linha de situação (Válida/Anulada por questão), linha do gabarito do PDF e, por cartão, a letra
  marcada em Q01 a Q50 (célula vazia = sem resposta).

O importador usa a aba `Respostas` como fonte e recalcula tudo no servidor; os totais da aba `Correção` servem
apenas de **conferência cruzada** (divergência bloqueia a gravação). O código do cartão (por exemplo
`861710-2A4AA3`) tem o mesmo formato de `ProvaGerada.codigo`, gerado por `codigo_prova`; o importador deve
localizar a prova por ele e comparar o gabarito do PDF com `Alternativa.eh_correta`, parando se divergir. Essa
correspondência ainda precisa ser confirmada contra os registros de produção.

**Marcações inválidas.** Dupla marcação e rasura são questionadas durante a leitura e resolvidas por uma
pessoa, que grava uma letra ou deixa em branco. A planilha final, portanto, não as distingue. Para 2026.2 o
indicador de marcações inválidas fica "não disponível na fonte". Para os próximos semestres, o importador
aceita uma aba opcional `Decisões humanas` (cartão, questão, motivo, resultado), que alimenta o indicador.

**Provas corrigidas manualmente.** Tanto "Desblocados" (alunos de sala especial: só turma, nome e nota, sem
RGM) quanto a Reposição (lista assinada à mão, com RGM, nome, turma e nota, e "FALTOU" para ausentes) têm só a
nota final. São importados como `ResultadoManual`: sem análise por questão. Sem RGM, a associação ao estudante
é por nome normalizado e **sempre confirmada por uma pessoa** na fila de conferência. A lista manuscrita deve
ser digitada em planilha pela coordenação; ler manuscrito automaticamente seria arriscado para notas.

Sujeiras já visíveis nas amostras, que a validação precisa tratar com mensagem clara: RGM com e sem hífen,
RGM ausente, CPF digitado no campo do RGM, nome do cartão divergente do cadastro, turma do cabeçalho em
formas diferentes (`A`, `P4A`, `P4-A`, `P4 A`) e observações livres do leitor. Cartões com identificação
duvidosa entram em uma fila de conferência manual em vez de serem associados automaticamente a um estudante.

## 6. Psicometria

Por questão, no semestre e na prova: estudantes que fizeram a prova (N); que responderam (N válido);
acertos, erros, brancas e inválidas, cada uma com nº e %. Os dois denominadores (N e N válido) aparecem
rotulados para não haver ambiguidade. Índice de dificuldade clássico = acertos / N, classificado pela
`FaixaDificuldade` vigente.

Além do pedido, e por serem padrão em testes de saúde (NBME): índice de discriminação (extremos 27% e
correlação ponto-bisserial) e frequência por alternativa para detectar distratores que ninguém marca ou
que atraem os melhores estudantes. Questões anuladas (em 2026.2, por exemplo, quatro itens de um componente no 4º período) são excluídas da
psicometria e registradas em `AnulacaoQuestao`; gabarito alterado após a aplicação exige novo registro e
recálculo.

**Configuração prévia das faixas.** Antes da primeira análise de um semestre, o usuário confirma na tela
de configuração as faixas de dificuldade (o sistema pré-preenche a sugestão, marcada como "proposta, não
validada pelo NDE") e as metas do blueprint. A análise não roda sem essa confirmação. Cada análise guarda a
versão das faixas usada, de modo que relatórios antigos continuam reproduzíveis quando o NDE mudar os
limites; reclassificar um semestre com outras faixas é uma ação explícita.

A psicometria usa só os cartões lidos (aba `Respostas`). Resultados manuais não entram nela. Limite real:
com turmas pequenas as estimativas são instáveis. A tela mostra o N e sinaliza amostras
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

**Carga inicial do checklist NAPED (Manual 2024, Apêndice B).** Os critérios 1 a 22 viram o catálogo
inicial (os de 23 a 26 são para itens discursivos, não usados em 2026.2): 1 texto-base coerente com os
objetivos e com uma única situação-problema; 2 texto-base claro e sem informação desnecessária; 3 imagens
pertinentes e de boa qualidade; 4 enunciado claro, direto e preciso; 5 alternativas não longas; 6 alternativas
sem repetir palavras do texto-base; 7 alternativas em ordem lógica e padronizadas; 8 sem termos absolutos
(sempre, nunca…) ou negativos que levem ao acerto por exclusão; 9 distratores plausíveis, sem pegadinha; 10
referências do acervo da Biblioteca do UNIPÊ; 11 publicações de terceiros, confiáveis e em ABNT; 12 material
próprio identificado como tal; 13 classificação de Bloom informada; 14 a 16 resposta única (opções coerentes,
paralelismo sintático e semântico, concordância com o enunciado); 17 a 19 resposta múltipla (afirmações
independentes, ao menos uma correta e uma incorreta, chave equilibrada); 20 a 22 asserção-razão (proposições
ligadas ao contexto, estrutura simples, julgáveis independentemente). O catálogo recebe ainda as falhas do guia
NBME que o Manual não cobre (dados numéricos inconsistentes, termos vagos de frequência, "nenhuma das
anteriores", alternativas que dão dica ao examinando experiente) e as diretrizes do item 3.3 do Manual
(texto-base não pode ser pretexto; a resposta deve ser deduzível antes de ler as alternativas).

**Conflito a resolver:** o critério 14 do Manual pede cinco alternativas na resposta única, mas a minuta de
2026.2 exige quatro (exceto asserção-razão), e as planilhas de 2026.2 só têm A a D. O critério vira
parametrizado por semestre (nº de alternativas esperado), com 4 em 2026.2.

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
em ações formativas, usando esse cadastro. Os três domínios de avaliação das DCN 2025 (cognitivo, psicomotor, atitudinal, art. 37) e o plano de ação
individual para baixo desempenho (art. 37, § 1º) orientam esses módulos; a Prova Integrada é domínio
cognitivo. Nada disso é criado na Fase 1 além de manter as chaves compatíveis.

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
| Aderência ao formato Enamed | % de itens de resposta única com quatro alternativas (o Edital Enamed 71/2026 prevê 100 questões de múltipla escolha, 4 alternativas, uma resposta correta); resposta múltipla e asserção-razão aparecem à parte |
| Alinhamento à Matriz Inep 478/2025 | % de itens por área (7), competência (15), rede/cenário (6, com ênfase em atenção primária e secundária conforme o art. 7º) e conteúdo (21), com cobertura dos descritores não avaliados |
| Alinhamento às DCN 2025 | % de itens por competência (27 do art. 8º) e por área (Atenção, Gestão e Educação em Saúde, art. 6º) |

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

Resolvidas com o material recebido em 09/12/2026: formato da leitura óptica (seção 5); datas-limite de
2026.2 (minuta); metas por componente (Quadro 1 da minuta, já em `grade_2026_2.json`); Manual de Elaboração
de Provas (checklist e campos do item); anuladas (etapa de pré-análise); marcações inválidas (decisão
humana durante a leitura); provas manuais (`ResultadoManual`); metas do blueprint e faixas de dificuldade
(configuração do usuário antes da análise); matriz de referência (Portaria Inep 478/2025) e competências
(DCN 2025); lista da Reposição de 03/12/2026 (digitada pela coordenação, a conferir contra a folha
assinada na importação).

Ainda dependem da coordenação:

1. Eixos transversais e tarefas clínicas: a Portaria não os lista; a coordenação define o cadastro inicial.
2. Confirmar a numeração real das provas aplicadas contra `ProvaGerada` em produção.
3. Restringir o acesso à pasta do Drive e redigir a nota institucional sobre tratamento de dados dos
   estudantes (as planilhas contêm nome, RGM e CPF; a coordenação informou que o acesso será restrito após a
   elaboração da aplicação).
4. Validação das faixas de dificuldade pelo NDE, quando ocorrer. O sistema já opera com a proposta
   marcada como provisória.

Limites reais: o checklist inicial segue o Manual do UNIPÊ (2024) e o guia NBME. O guia INEP 2023 ainda não
foi analisado em detalhe; o guia INEP 2026 só até o sumário; o PPC
não estava no pacote. A classificação de Bloom do Manual vem de uma figura (Anexo 1) que não pôde ser lida
como texto; as seis categorias de Bloom revisado serão cadastradas manualmente e conferidas com você. Este
documento reduz risco, mas não promete ausência de defeitos, e as classificações geradas não constituem
validação clínica dos itens.


## Decisões do PR 5 (importação da leitura óptica)

- A identidade do estudante é o HMAC do **CPF** (o RGM está ausente na maioria dos cartões; o CPF consta em todos). O CPF nunca é gravado; o RGM, quando existe, é guardado em `Estudante.matricula`. Um estudante que apareça só com RGM em uma prova e só com CPF em outra vira dois cadastros: limitação conhecida, a ser tratada na unificação manual.
- Fluxo: planilha `.xlsx` (abas "Correção" e "Respostas") → pré-análise com anuladas informadas pelo usuário → prévia sem gravar resultados → confirmação com recibo (`ImportacaoRegistro`). Confirmar duas vezes não duplica; erros de validação impedem a confirmação; a prévia expira em 24 h e o conteúdo dela é apagado ao confirmar ou cancelar.
- Nota = 3,0 × acertos ÷ (questões marcadas e válidas + anuladas), como na planilha original: questão anulada vale acerto para todos, mesmo em branco (regra confirmada pela coordenação; antes do PR 17 as anuladas ficavam fora do cálculo). Importações anteriores mantêm a nota que foi gravada. A prévia compara "Marcadas" da planilha com o recalculado e avisa divergências.
- Observações da planilha original (que citam nomes) não são importadas.
- Fora deste PR: notas manuais (Desblocados e Reposição) e as análises psicométricas.

## Decisões do PR 6 (notas manuais)

- Desblocados e Reposição trazem só Turma, Nome e Nota (sem CPF/RGM). Cada nome é vinculado, por comparação sem acento/caixa, a um estudante que já tenha leitura óptica no mesmo semestre; sem correspondência, cria-se um cadastro provisório com código derivado do nome (domínio separado do CPF). Nomes ambíguos bloqueiam a confirmação. Homônimos e grafias diferentes podem gerar cadastros duplicados: revisar manualmente.
- Um estudante só pode ter uma nota por tipo e semestre; a mesma planilha não é importada duas vezes. Notas manuais não entram na psicometria por questão (não há respostas).
- A análise psicométrica fica para o PR 7.

## Decisões do PR 7 (psicometria)

- Análise clássica por prova: provas de turmas diferentes com o mesmo código impresso são agrupadas (mesmo gabarito). Se as turmas informaram anuladas diferentes, usa-se a união e a tela avisa.
- Convenções: branco conta como não acerto; anuladas ficam fora; dificuldade p = acertos ÷ todos os estudantes (difere do cálculo da nota, que ignora brancos); discriminação = correlação ponto-bisserial do item com o total nos demais itens; D = diferença de p entre os 27% melhores e os 27% piores; KR-20 e erro-padrão de medida para a prova.
- Faixas de dificuldade, discriminação mínima e tamanho mínimo de amostra não têm valor padrão: são definidos por semestre pela coordenação/NDE (`gerenciar_configuracao`) e a análise só roda depois disso.
- Ainda não liga a questão analisada ao banco de questões (`Questao`) nem compara com a dificuldade prevista: isso depende da posição das questões em cada prova gerada e fica para o PR do blueprint.

## Decisões do PR 8 (blueprint: previsto × observado)

- O vínculo entre a prova importada e o banco usa o código impresso no cartão: `ProvaGerada.codigo` = `ProvaAplicada.codigo_prova`, e a posição N da prova é `questao_ids[N-1]`. Se não houver prova gerada com o código, se houver seleções conflitantes ou se o número de questões divergir, a tela avisa e não mostra o vínculo (nada é inferido). Isso só funciona para provas geradas pelo sistema; as geradas fora dele não têm vínculo.
- Comparam-se, por prova: dificuldade prevista pelo elaborador × classe observada (psicometria), Bloom confirmado pelo NAPED × meta, e a competência classificada. Questões com diferença de dois níveis ou mais entre prevista e observada são sinalizadas.
- As metas de composição (dificuldade e Bloom, cada conjunto somando 100%) são opcionais e definidas por semestre; não há valores padrão.
- Pendentes, por dependerem de definição da coordenação: metas por componente, eixos transversais e tarefas clínicas.

## Decisões do PR 9 (resultados, evolução e exportações)

- Os painéis de resultados por componente, competência (DCN), nível de Bloom e turma, e a evolução entre semestres usam só dados agregados (p médio das questões vinculadas ao banco). Exigem a permissão de painéis agregados, portanto o NDE os vê sem acesso a estudantes. Sem configuração psicométrica do semestre, nada é calculado; questões sem vínculo com o banco são contadas e excluídas, não inferidas.
- Médias por turma vêm apenas das provas de leitura óptica; notas manuais (reposição, segunda chamada etc.) aparecem só como contagem, para não misturar populações.
- Exportações agregadas (CSV) são auditadas. A exportação identificada de notas exige, ao mesmo tempo, as permissões de exportação identificada e de ver dados identificados, só funciona por POST, não é armazenada em cache, é auditada sem nome/matrícula nos filtros (apenas semestre e nº de linhas) e neutraliza células que começam com `=`, `+`, `-`, `@`, tab ou CR (injeção de fórmulas em planilhas).
- Limites: a evolução depende de haver configuração psicométrica e prova importada em cada semestre comparado; a ligação de estudantes entre semestres não é feita aqui.

## Decisões do PR 10 (plano de desenvolvimento docente)

- O plano é coletivo: cada ação tem tema, título, indicador de origem, público, responsável, prazo e situação (planejada, realizada, cancelada). Não há campo nem dado de docente individual, e a tela orienta a não registrar nomes.
- A lista de indicadores só ordena os piores valores agregados (critérios do check list com menor atendimento, atrasos de envio, concordância de Bloom) e mostra os números. Não há limiares embutidos, porque a coordenação/NDE ainda não os definiu, e não há IA: a sugestão não vira ação sem que alguém a salve.
- Ver o plano exige a permissão de painéis agregados (inclui o NDE). Criar e editar exige a permissão de gerenciar classificação (Coordenação e NAPED). Cada gravação entra na auditoria só com o semestre.
- Limites: não há histórico de versões das ações, nem vínculo com frequência em oficinas ou efeito sobre indicadores do semestre seguinte; isso pode vir depois de a coordenação definir como acompanhar a eficácia.

## Decisões do PR 11 (catálogos editáveis e parâmetros da prova)

- Competências das DCN, eixos transversais e tarefas clínicas são novos tipos do catálogo (`ItemMatriz`), **vazios por padrão**: nenhum texto foi inventado. A Coordenação os carrega pela tela "Catálogos da matriz", em lote (`número;texto`, tudo ou nada) ou item a item (ativar/desativar). Itens já usados em classificações não são apagados, só desativados.
- Enquanto um catálogo não tiver itens ativos, a classificação não pede nada dele. Quando tiver, o NAPED marca os itens na tela de classificação (campo `complementos`), validados no servidor contra os itens ativos. A IA não propõe esses itens, porque o catálogo ainda não foi aprovado.
- Os resultados passam a ter uma tabela de p médio por item de cada catálogo complementar, no painel e no CSV agregado, só para questões vinculadas ao banco e com classificação confirmada.
- Por semestre, a Coordenação pode definir a nota máxima e o número padrão de alternativas (`ConfiguracaoProva`). Sem configuração, continua valendo a nota 3,0 e o número de alternativas é escolhido na importação. A fórmula da nota não muda. A configuração vale para importações novas; provas já importadas guardam a nota máxima com que foram calculadas.
- Limites: mudar a nota máxima depois de importar não recalcula provas antigas; a regra de nota continua única para todo o sistema (só o teto é configurável).

## Decisões do PR 12 (retenção de dados e lacunas de configuração)

- A retenção é um comando manual, `python manage.py anonimizar_estudantes --meses N [--executar]`. O prazo é sempre informado por quem executa: não há padrão, porque a coordenação ainda não o definiu. Sem `--executar` o comando só conta (simulação); com ele, apaga nome e matrícula de quem está sem atividade (importações ou cadastro) há mais de N meses e marca `anonimizado_em`. Fazer o backup do SQLite antes de `--executar`. A execução é atômica, é auditada só com contagens e é idempotente.
- Notas, respostas e código pseudonimizado permanecem, então painéis agregados e psicometria não mudam. O código continua sendo um pseudônimo: só deixa de poder ser ligado a uma pessoa se a chave `QUALIDADE_PSEUDONIMO_KEY` for descartada ou se CPF/RGM não existirem mais nas planilhas de origem. Isto precisa constar da política que a coordenação decidir.
- O comando também limpa o conteúdo de prévias de importação vencidas (mais de 24 h e nunca confirmadas), que ainda guardavam nomes.
- Estudante anonimizado sai do vínculo por nome das notas manuais; se o mesmo estudante for importado depois, o cadastro anonimizado é reaproveitado e o nome continua apagado.
- O comando não está agendado; rodar periodicamente é decisão de implantação. Anonimização não se desfaz.
- A tela "O que falta definir no semestre" lista, só em leitura, faixas psicométricas, metas, parâmetros da prova, prazos, catálogos vazios e provas importadas sem prova gerada correspondente, separando pendências obrigatórias das opcionais. Se o banco de resultados falhar, a tela omite essa verificação em vez de quebrar.

## Decisões do PR 13 (relatórios em xlsx, docx e pdf)

- Um único relatório do semestre, dividido em seções independentes (elaboração, check list, classificação, psicometria, blueprint, resultados, evolução, plano docente, lacunas; depois, gráficos e alertas). Dá para exportar tudo (completo) ou só as seções marcadas (parcial), em Excel, Word ou PDF. O CSV de cada painel continua existindo.
- O conteúdo é só agregado: não há nome, matrícula nem resposta individual. A exportação exige a permissão de exportar agregado (inclui o NDE) e é auditada com semestre, formato e seções, sem dado pessoal. A exportação identificada de notas continua separada, com dupla permissão.
- Seção sem dados (por exemplo, psicometria sem faixas, ou banco de resultados indisponível) sai com um aviso, não com números inventados. Falha ao gerar o arquivo não grava nem audita nada e devolve uma mensagem clara.
- Textos digitados por pessoas (títulos de ações, por exemplo) são neutralizados contra injeção de fórmulas no Excel e escapados no PDF.
- Novas dependências: `python-docx` e `reportlab` (fixadas em `requirements.txt`; `pip-audit` sem vulnerabilidades conhecidas). Instalar com `pip install -r requirements.txt` antes de recarregar o app.
- Limites: o PDF usa a fonte padrão, sem gráficos; o relatório é de tabelas e avisos. Não há modelo institucional (cabeçalho, logotipo, assinatura): isso depende de a coordenação definir o padrão.

## Decisões do PR 14 (painel gráfico interativo)

- O painel gráfico (`/app/qualidade/graficos/`) desenha, no navegador, gráficos a partir de um endpoint JSON só de agregados (`graficos/dados/`), com a mesma permissão dos painéis agregados e sem cache. O JSON nunca contém nome, matrícula ou resposta de estudante. Gráficos: situação da revisão, check list, dificuldade prevista × observada × meta, Bloom × meta, dificuldade × discriminação, dificuldade média por componente, competência, Bloom e catálogos complementares, nota por turma e evolução entre semestres.
- Interatividade: filtros de semestre e prova, dica de valor, ocultar séries pela legenda e, nos gráficos de dificuldade média, clicar na barra para listar as questões da categoria (prova, número, p e classe; sem texto da questão).
- Acessibilidade: cada gráfico tem descrição, `aria-label` e uma tabela equivalente ("Ver como tabela"); a paleta é segura para daltonismo e as linhas usam tracejados diferentes; respeita a preferência de movimento reduzido.
- Biblioteca: Chart.js 4.6.3 (licença MIT), servida pelo próprio sistema em `qualidade/static/qualidade/vendor/`, sem CDN nem chamada externa. Todo texto é inserido por `textContent`, nunca por HTML.
- Sem faixas da psicometria, não há dificuldade observada, dispersão nem médias por dimensão: o painel avisa em vez de inventar. Metas só aparecem quando definidas. Provas ou turmas abaixo do mínimo de estudantes configurado geram aviso de cautela.
- `desempenho.itens_vinculados` passou a concentrar a leitura das questões vinculadas ao banco, usada tanto pelas médias por dimensão quanto pelo painel.
- Limites: não é um construtor livre de painéis; os gráficos são os definidos aqui. Depende de JavaScript (há `noscript` apontando para as tabelas e o relatório). Os gráficos ainda não entram no PDF e no Word (próximo PR).

## Decisões do PR 15 (gráficos nos relatórios)

- O relatório ganhou a seção "Gráficos", com os mesmos gráficos do painel interativo, em imagem PNG dentro do PDF, do Word e do Excel (aba "Gráficos"). Entra no relatório completo e pode ser escolhida no parcial. Gráficos específicos de prova (dificuldade, Bloom, dispersão) saem para cada prova importada do semestre.
- Os gráficos são desenhados no servidor com o Pillow e a fonte Vera que já acompanha o `reportlab`, a partir da mesma especificação usada pelo painel (`graficos.py`). Não foi adicionada nenhuma dependência (o matplotlib exigiria cerca de 100 MB a mais no servidor, e a fonte embutida do Pillow não tem acentuação).
- Acessibilidade e impressão: as séries usam hachuras diferentes e os valores ficam escritos nas barras; cada imagem no Word tem texto alternativo, e a tabela equivalente continua nas seções do relatório.
- Seção sem dados traz aviso. Se um gráfico falhar ao ser desenhado, o relatório sai assim mesmo, com uma nota apontando para a tabela correspondente.
- Limites: os gráficos do relatório são estáticos (sem interação); o desenho é mais simples que o de uma biblioteca gráfica (sem animação, sem rótulos que evitam sobreposição em dispersões muito densas: rótulos só nos pontos com alerta, até 25).

## Decisões do PR 16 (limiares de alerta)

- Cada semestre pode ter limiares de alerta (`/app/qualidade/alertas/configurar/`), todos opcionais: critério do check list atendido em pelo menos X%; envios após o prazo no máximo X%; concordância de Bloom elaborador × NAPED de pelo menos X%; KR-20 da prova de pelo menos X; dificuldade média (p) do componente entre um mínimo e um máximo. Não existe valor padrão nem sugestão: indicador sem limiar não gera alerta, e semestre sem nenhum limiar só mostra o aviso de que nada foi comparado.
- O painel `/app/qualidade/alertas/` (permissão dos painéis agregados, inclusive NDE) lista os limiares definidos e os alertas, em linguagem de "ponto de atenção". Definir limiares exige a permissão de configuração (Coordenação) e é auditado só com o semestre. Os alertas falam de critérios, provas e componentes: nunca de docentes ou estudantes.
- Os limiares de resultados (KR-20 e p médio) dependem das faixas da psicometria e do banco de resultados; sem eles, ou se a leitura falhar, o painel mostra um aviso e mantém os alertas de elaboração.
- A seção "Alertas por limiar" entra no relatório (Excel, Word e PDF) e o item aparece, como opcional, em "O que falta definir". Migração aditiva `0012_limiares_alerta` (nada a fazer além do `migrate` do deploy).
- Limites: só comparação simples contra limiar; não há severidade, histórico de alertas nem notificação por e-mail. Os valores a adotar são decisão do conselho pedagógico.

## Decisões do PR 17 (anulada vale acerto)

- Por decisão da coordenação, a questão anulada vale acerto para todos os estudantes, mesmo em branco, e entra no cálculo: nota = nota máxima × acertos ÷ (questões marcadas e válidas + anuladas). Brancos comuns continuam fora do cálculo. É a regra da planilha de correção da leitura óptica da P5A.
- Vale para novas importações. Notas já gravadas não são recalculadas; para recalcular seria preciso reimportar (o sistema recusa o mesmo arquivo duas vezes), então qualquer correção de importação anterior deve ser combinada antes.
- A psicometria (dificuldade, discriminação, KR-20) continua deixando as questões anuladas fora, porque medem o comportamento das questões válidas.

## Decisões do PR 18 (recálculo de notas importadas)

- Comando `manage.py recalcular_notas --semestre S [--prova CÓDIGO] [--executar]` refaz marcadas, acertos e nota das provas de leitura óptica já importadas com a regra vigente (anulada vale acerto). Usa só o que a importação guardou: respostas, gabarito, anuladas e nota máxima da prova. Não altera nome, matrícula, código, respostas nem as notas manuais.
- Sem `--executar` é só simulação: imprime, por prova, quantas notas mudariam e a média antes e depois. Com `--executar`, cada prova é gravada em uma transação; se falhar, a prova volta ao estado anterior. Prova com respostas incompatíveis com o gabarito é ignorada com aviso e não impede as demais.
- É idempotente: rodar de novo não muda nada. Fica um registro de auditoria só com contagens (semestre, provas, notas alteradas); a saída do comando também não traz dado de estudante.
- Procedimento recomendado: backup do SQLite, simulação, conferência das médias e só então `--executar`. O comando não faz o backup sozinho.
- Limite: o comando não substitui a regra de importação; novas importações já usam a regra nova desde o PR 17.

## Decisões do PR 19 (página inicial em cartões)

- A página inicial da qualidade deixou de ser uma lista de links e passou a mostrar atalhos em cartões, agrupados em cinco etapas numeradas, na ordem de uso a cada semestre: 1) preparar o semestre (o que falta definir e configuração, esta só para quem pode configurar), 2) elaborar e revisar, 3) importar os resultados, 4) analisar, 5) agir e registrar; os dados identificados ficam à parte, só com a dupla permissão. Uma caixa em destaque no topo explica essa ordem. Cada cartão tem ícone, título e uma linha de descrição; as permissões de cada atalho continuam as mesmas das telas de destino, e a tela de destino segue exigindo a permissão por conta própria.
- Os atalhos de configuração (faixas da psicometria, metas da prova, limiares de alerta, parâmetros da prova, catálogos) passaram a aparecer na página inicial, que antes só listava dois deles.
- Visual: mesmo tema metálico azul e amarelo do sistema, em CSS próprio (`pre_auditoria.css`), com ícones SVG embutidos (sem biblioteca nem arquivo novo). Foco visível por teclado, movimento reduzido respeitado, uma coluna em telas estreitas. O cartão de dados identificados tem destaque vermelho.
- Removido o texto "Em construção", que já não descrevia o estado do sistema.
