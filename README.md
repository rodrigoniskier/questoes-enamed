# Questões ENAMED + IA

Aplicação Django para elaborar questões, revisar itens e montar avaliações de Medicina.

O fluxo de submissão oferece **Enviar e criar outra no mesmo estilo**, **Enviar e selecionar outro estilo de questão** e **Enviar e concluir**. Os dois primeiros mantêm componente curricular, professor, e-mail e destino da prova na sessão do navegador. Conteúdo, alternativas, gabarito, imagem, comando de IA e checklists são reiniciados. A continuidade funciona sem colocar dados pessoais na URL e separa contextos de abas diferentes.

## Problema, público e resultado

**Problema.** Elaborar questões, revisá-las e montar avaliações de Medicina com padrão e rastreabilidade dá trabalho e se espalha entre arquivos e pessoas.

**Para quem.** Professores e coordenadores de cursos de Medicina que produzem e revisam itens de avaliação.

**O que entrega.** Aplicação para elaborar questões com apoio de IA, revisar itens e montar avaliações, com fluxo de envio que permite criar várias questões seguidas sem repetir os dados de contexto.

**Tecnologias.** Python, Django, SQLite, SQL, pnpm, Ruff, GitHub Actions, PythonAnywhere.

**Qualidade e evidências.** 357 funções de teste automatizadas; workflow de qualidade (lint e testes) no GitHub Actions. Licença MIT.

## Desenvolvimento

Python 3.10 ou superior. Crie um ambiente virtual, instale `requirements.txt` e configure `.env` a partir de `.env.example`. Para desenvolvimento, defina `DJANGO_DEBUG=true`, hosts locais e um caminho de banco de dados separado em `DJANGO_DATABASE_PATH`. Crie um banco local separado; bancos e relatórios privados não são versionados.

```sh
python manage.py migrate
python manage.py runserver
```

O CSS compilado está versionado: Node não é necessário no PythonAnywhere. Para alterar classes/utilitários, instale as dependências de desenvolvimento com `pnpm install --frozen-lockfile` e execute `pnpm run build:css`.

## Validação

```sh
python -m pip install -r requirements-dev.txt
python -m ruff check questoes bulk_submit gerador_provas pre_auditoria
python -m ruff format --check questoes bulk_submit gerador_provas pre_auditoria
python manage.py test --settings=gerador_provas.test_settings
python manage.py makemigrations --check --dry-run --settings=gerador_provas.test_settings
python -m pip_audit -r requirements.txt
```

Testes usam banco em memória, e-mail simulado e IA simulada. Nenhuma geração paga ou notificação real é necessária para validar o fluxo.

## Implantação no PythonAnywhere

**Gerador de provas.** As alternativas mantêm a ordem do banco, inclusive as combinações A–D de resposta múltipla. A prévia mostra a distribuição das letras corretas. Preencha **Período da prova** e **Turma** para identificar a capa e o gabarito comentado. Sobre a versão anterior instalada, execute `git pull --ff-only origin main` e clique em **Reload** na aba Web.

Atualização de 09/12/2026 — **Sistema de gestão da qualidade da avaliação (base).** Novo app `qualidade` em `/app/qualidade/`, com perfis de acesso (grupos Coordenação, NAPED, PROAPE, Comissão de Qualidade, NDE e Colegiado), registro imutável de acessos e um segundo banco SQLite privado (`private/resultados.sqlite3`, fora do Git) para dados de estudantes. Arquitetura e escopo: [docs/SISTEMA_QUALIDADE_ARQUITETURA.md](docs/SISTEMA_QUALIDADE_ARQUITETURA.md). **Antes do deploy**, acrescente ao `.env` de produção `QUALIDADE_PSEUDONIMO_KEY` com uma chave aleatória de pelo menos 32 caracteres (guarde uma cópia: trocá-la muda os códigos dos estudantes). Depois execute `git pull --ff-only origin main && bash ops/deploy_pre_auditoria.sh` e clique em **Reload**; o script agora também faz backup do banco de resultados (quando existir) e executa `migrate --database resultados`. As migrações são aditivas e não alteram as tabelas existentes. Para acessar `/app/qualidade/`, a pessoa precisa de conta com acesso à equipe (`is_staff`, necessário para entrar pelo login do Admin) e pertencer a um dos grupos acima; os grupos são criados apenas na primeira migração e os ajustes feitos depois no Admin são preservados.

Atualização de 13/11/2026 — **Restaurar questões excluídas.** Em **Questões excluídas (histórico)**, abra uma questão e clique em **Restaurar questão** ou marque várias na lista e escolha **Restaurar questões selecionadas**. A ação exige confirmação e permissão para alterar questões. Cada questão volta ao banco ativo com seu status, alternativas, pareceres e histórico. O Admin registra quem fez a restauração. Sobre a versão de 12/11 já instalada, execute `git pull --ff-only origin main` e clique em **Reload** na aba Web.

Atualização de 12/11/2026 — **Grade do 8º período e metas por tipo de prova.** Com o ambiente virtual ativo, execute `git pull --ff-only origin main && bash ops/deploy_pre_auditoria.sh`. O script faz o backup e aplica a migração da grade. Em seguida, clique em **Reload** na aba Web.

Atualização de 06/11/2026 — **Editar e reenviar pelo app Submeter.** No banco do componente, qualquer visitante pode editar o conteúdo de uma questão do semestre ativo e reenviá-la para avaliação. O reenvio devolve a questão a **Pendente** e registra a alteração no histórico. A edição da identificação do professor, do componente e do destino da prova pelo editor de reenvio exige acesso de gestão. A listagem e o editor solicitam que o navegador não armazene a página em cache.

Atualização de 04/11/2026 — **Confirmar exclusão no Admin, preservando o histórico:** a exclusão individual ou em lote passa a retirar a questão do banco ativo por arquivamento, com data e responsável. O botão **Confirmar exclusão** volta a aparecer mesmo quando há pareceres e decisões protegidos. O conteúdo, a imagem, as alternativas, os pareceres, as decisões, as evidências e as alterações permanecem preservados. A seção **Questões excluídas (histórico)** permite consulta somente leitura, com as permissões de consulta da questão. A confirmação exige a permissão `delete_questao` e CSRF. Questões excluídas deixam de aparecer no banco, nas novas provas, nas seleções assinadas e nas contagens administrativas. Enquanto a questão está excluída, links de correção deixam de aceitar alterações e notificações pendentes ficam bloqueadas.

Esta atualização exige a migração aditiva `questoes.0020_questaoexcluida_alter_questao_options_and_more`. Ela acrescenta os dados de exclusão sem alterar o conteúdo ou excluir registros existentes. **Após o pull, execute `bash ops/deploy_pre_auditoria.sh` com o ambiente virtual ativo e depois clique em Reload na aba Web.** O script faz backup consistente e aplica a migração. Não há novas dependências. Não foi executada exclusão em produção durante o desenvolvimento.

Complemento de 04/11/2026 — **Variantes do comando duplicado:** a omissão também reconhece enunciados genéricos como “Considerando o texto-base, analise as afirmativas a seguir:” e instruções compostas no texto-base, como “analise as afirmativas e marque a alternativa que informa apenas as corretas”. Comandos com informação adicional continuam preservados. O caso reportado foi reproduzido e coberto na impressão/PDF, no TXT e no navegador. Sem novas migrações ou dependências: atualizar a `main` e clicar em **Reload** na aba Web.

Atualização de 04/11/2026 — **Comando único na resposta múltipla:** ao montar a prova para impressão/PDF ou exportar em TXT, o app omite o enunciado automático quando o texto-base termina com uma instrução para avaliar as afirmativas ou selecionar a alternativa. Também omite um enunciado personalizado repetido integralmente como última instrução do texto-base, desconsiderando diferenças de acentos, maiúsculas, espaços e pontuação final. Comandos personalizados diferentes são mantidos. A verificação vale para questões existentes e novas, sem modificar o conteúdo salvo, as afirmativas, as combinações ou o gabarito. Este ajuste não adiciona migrações nem dependências: sobre a versão com `0019` aplicada, basta `git pull --ff-only origin main` e **Reload** na aba Web.

Atualização de 04/11/2026 — **Resposta múltipla e semestre na capa:** o enunciado de novas questões de resposta múltipla aparece preenchido com o padrão, pode ser editado pelo professor e é preservado na prova e nas prévias. No admin, a aba **Alternativas** permite revisar as afirmativas; a nova aba **Combinações A–D** permite carregar e editar as quatro combinações finais. Deixar o campo vazio reativa a geração automática. O servidor valida as combinações contra as afirmativas salvas na mesma operação, exige quatro opções distintas, exatamente uma correta e cada afirmativa presente em duas opções e ausente em duas. Essa regra também vale para a geração automática e elimina o atalho de identificar uma única alternativa conhecendo apenas uma afirmativa. As combinações personalizadas entram no histórico e acompanham as cópias entre componentes. Se uma revisão das afirmativas invalidar uma personalização anterior, o editor de reenvio volta à geração automática e registra essa mudança. A capa informa o semestre dos componentes selecionados, logo abaixo do período.

Esta atualização adiciona somente a migração `questoes.0019_questao_combinacoes_personalizadas`, necessária para guardar as combinações editadas. Ela preserva o conteúdo e as alternativas existentes, mantendo o modo automático como padrão. Não há novas dependências. **Após o pull, aplique a migração antes de recarregar o site**, usando o procedimento de backup e atualização já existente, com o ambiente `myenv` ativo:

```sh
git pull --ff-only origin main && bash ops/deploy_pre_auditoria.sh
```

Depois, clique em **Reload** na aba Web do PythonAnywhere. Esse mesmo pull inclui o popup e a aba de histórico descritos abaixo; não é necessário fazer duas atualizações separadas.

Atualização de 04/11/2026 — **Escolha de nova questão ou reenvio e histórico no admin:** ao avançar na seleção de período, componente e tipo, um popup oferece **Nova questão** (abre o formulário selecionado) e **Reenvio de questão ajustada** (abre o banco daquele componente, com a ação de editar e reenviar conforme as permissões existentes). Cancelar ou pressionar Escape mantém as seleções.

Na edição de uma questão no Django Admin, a aba **Histórico de Alterações** exibe data, responsável, orientação recebida e comparação dos campos antes/depois, incluindo alternativas e gabarito. Também permite comparar a primeira versão disponível com a última versão registrada. Versões antigas já preservadas são aproveitadas; alterações que nunca tiveram histórico não são reconstruídas. Novos reenvios preservam a orientação e registram inclusive a ausência de mudanças. O histórico é somente leitura e respeita o acesso ao admin da questão. Não há novas migrações, dependências ou arquivos estáticos nesta atualização: sobre a versão de 03/11 já instalada com a migração `0018`, basta `git pull --ff-only origin main` e **Reload** na aba Web do PythonAnywhere. Não é necessário executar o script de deploy completo para estes dois ajustes.

Atualização de 03/11/2026 — **Edição completa e reenvio:** em `/app/submeter/visualizar/?componente=<id>`, cada questão tem a ação **EDITAR E REENVIAR** para administradores com permissão de alterar questões. O editor permite corrigir identificação do professor, componente ativo do mesmo semestre, tipo, destino, textos, imagem, alternativas, gabarito e justificativa. Pareceres anteriores ficam disponíveis para consulta, inclusive quando a questão precisa de revisões ou foi aprovada com sugestões.

Ao confirmar **SALVAR E REENVIAR PARA ANÁLISE**, a mesma questão retorna a **Pendente**, recebe uma nova pré-auditoria estrutural e aguarda decisão humana. A data original e o histórico são preservados, e os links antigos de correção expiram. Não há chamada paga de IA nem envio de e-mail nesse reenvio. Repetições não duplicam registros; alterações concorrentes bloqueiam sobrescritas e mantêm os textos do formulário. Esta etapa não acrescenta migrações ou dependências, mas a atualização da data de envio abaixo exige a migração `0018`. Um único pull e a execução do script de deploy abaixo aplicam os dois ajustes.

Atualização de 03/11/2026: **Data de envio** na listagem (com ordenação e filtro) e edição do Django Admin, nos cartões e nos detalhes da pré-auditoria, em `dd/mm/aaaa hh:mm`, no fuso local da aplicação. A migração `questoes.0018` adiciona o registro automático para todas as novas questões, inclusive lotes e importações. Edições e decisões preservam a data original. Para cópias entre componentes, a data corresponde à entrada da cópia no destino.

A migração recupera datas antigas dos recibos de submissão vinculados e dos registros de importação das cópias. Questões sem esses registros exibem **Não registrada**; a data da atualização não é usada como data de envio. Lotes antigos podem ter recibo apenas da última questão, portanto a data das demais não é estimada. Esta atualização exige `migrate` antes de recarregar a aplicação; use o script abaixo, que faz backup e verifica a preservação dos registros.

Atualização de 02/11/2026: [seleção, exportação em PDF e aprovação em lote](docs/PRE_AUDITORIA_PDF_LOTE.md). Esta mudança não adiciona migrações/dependências/estáticos; sobre a versão anterior já instalada, requer pull e Reload.

Atualização de nomenclatura e verificação do envio automático: [Precisa de Revisões e feedback SMTP](docs/FEEDBACK_PRECISA_REVISOES.md).

Para a atualização de pareceres de 27/10/2026, siga [o relatório e o procedimento manual de publicação](docs/PARECERES_NAPED_2026_2.md). Ele inclui as novas migrações, backup anterior ao pull, conferência dos registros e Reload manual.

Na primeira atualização que remove o SQLite do Git, siga obrigatoriamente [o procedimento que preserva o banco no disco](docs/OPERATIONS_2026_2.md). Nas atualizações posteriores, após o pull, use o script que exige `main` igual a `origin/main`, faz backup consistente do banco e das mídias e compara registros existentes. O banco existente não é restaurado pelo Git. Preserve `.env`, mídias e configuração WSGI.

```sh
git pull --ff-only origin main && bash ops/deploy_pre_auditoria.sh
```

O backup privado fica em `~/.private_backups/pre_auditoria/` até homologação. O script nunca restaura o banco. Ao final de um deploy validado, `ops/prune_backups.py` mantém só os 2 conjuntos de backup mais recentes (ajustável por `PRE_AUDIT_BACKUP_KEEP=N`; `all` desativa a poda), para não esgotar a cota do PythonAnywhere; baixe uma cópia externa antes de deploys importantes. A remoção manual de um backup específico exige o nome exato e confirmação explícita com `bash ops/remove_pre_auditoria_backup.sh <nome-do-backup.sqlite3>`. Após o script, recarregue a aplicação na aba Web e faça smoke test autenticado. Em rollback, retorne apenas o código a uma revisão conhecida, sem migrations destrutivas ou restauração de banco antigo sobre novos envios.

Importações, montagem/exportação de provas e alterações de destinos exigem usuário administrador. Submissão individual permanece pública. Respostas da IA são rascunhos e precisam de revisão pedagógica e factual humana.

## Pré-auditoria (em desenvolvimento)

O módulo está disponível em `/app/pre-auditoria/` para usuários com permissões `view_parecerpreauditoria` e `review_parecerpreauditoria`. Inclui painel com pré-visualização no formato do Gerador de Provas, checklist baseado no parecer, editor com histórico, solicitação de correção por link assinado e auditoria incremental com cursor persistido (até 25 itens). A aprovação excepcional de uma questão com pendências requer confirmação e justificativa do gestor; essa decisão fica registrada sem reescrever o parecer. A ação **EXCLUIR AUDITORIAS ANTERIORES** nunca remove o parecer mais recente; registros com decisões, evidências ou solicitações vinculadas são arquivados e permanecem rastreáveis. Cada chamada de IA é síncrona por questão; o navegador conduz o lote e a execução pausa se a página for fechada. A análise não substitui validação clínica, revisão humana nem conferência bibliográfica no acervo do UNIPÊ. Consulte a matriz e limites em [docs/PRE_AUDITORIA_MATRIZ.md](docs/PRE_AUDITORIA_MATRIZ.md) antes de habilitar para uso operacional.

## Decisões e limites

### Grade de Medicina 2026.2 e arquivo histórico

A grade em `questoes/data/grade_2026_2.json` reúne os nove blocos do Quadro 1, com 63 entradas e 50 questões por bloco após a atualização do 8º período. `questoes/catalog.py` reúne os blocos em cinco períodos (2º, 4º, 5º, 6º e 8º), com 50 componentes compartilhados. Nomes repetidos dentro do mesmo período utilizam um único banco de questões, indicam todas as turmas atendidas e adotam a maior meta solicitada. O 5º período inclui somente A e C, conforme o edital; componentes de períodos diferentes continuam separados, como em 2026.1.

A migração `0021_atualizar_grade_oitavo_2026_2` atualiza os cadastros existentes do 8º período. Medicina Legal e Deontologia atende A/B e C/D no mesmo banco, com meta de contribuição de seis questões para cada tipo de prova. Ao montar a Integrada ou a Reposição de C/D, selecione cinco questões desse componente. O painel **Meta de Contribuição** mostra as metas da Integrada e da Reposição e acompanha os envios por destino. Questões marcadas como **Integrada e Reposição** contam para as duas metas.

Após backup consistente e aplicação das migrações até 0014, execute:

```sh
python manage.py configurar_semestre_2026_2 --dry-run
python manage.py configurar_semestre_2026_2
```

O comando é atômico e pode ser repetido sem duplicações. A simulação desfaz todas as alterações. Cadastros inesperados impedem a consolidação. Registros de componentes existentes são reaproveitados; entradas repetidas passam a apontar para o cadastro compartilhado. Os nove blocos anteriores são arquivados pelo campo `Periodo.ativo`, sem exclusão de períodos ou componentes. Questões são vinculadas ao cadastro compartilhado, mantendo seus IDs, conteúdo, status, imagens, alternativas e recibos. Links e formulários abertos antes da consolidação continuam funcionando. O histórico de 2026.1 permanece integralmente preservado e inativo. A unicidade do nome do período continua sendo por semestre.

No gerador, selecione os componentes que comporão cada avaliação. A quantidade começa na maior meta de envio e pode ser reduzida para a prova da turma selecionada, sem alterar a meta ou o banco. Por exemplo, APSC VI atende A/B/C/D com meta de seis questões; a prova C/D pode usar cinco. Quantidades fora de 1 até a meta são rejeitadas no servidor. Selecionar dois links antigos do mesmo componente não duplica o banco na prova.

Os formulários de 2026.2 usam quatro alternativas; asserção-razão mantém a chave padrão de cinco respostas. Questões históricas não são reescritas. A marca pública e administrativa passa a ser QUESTÕES MEDICINA, com as logos existentes `static/images/logo.jpg` (UNIPÊ) e `static/images/naped.jpg` (NAPED), e o crédito de produção no rodapé.

Transações e uma chave única por formulário evitam questões parciais e repetição do mesmo POST, inclusive entre processos e após exclusão administrativa da questão. Um novo formulário ainda permite enviar conteúdo igual intencionalmente. SQLite pode rejeitar gravações concorrentes sob carga: a mensagem preserva o texto e permite tentar novamente.

Notificações administrativas registram o último status entregue para que repetir a ação em lote reenvie apenas as falhas. SMTP não oferece garantia de entrega exatamente uma vez: uma interrupção após envio e antes do registro ainda pode exigir conferência manual.

Chamadas Gemini usam `google-genai`, timeout de 60 segundos, saída limitada e uma tentativa. Cotas globais e por origem usam SQLite privado compartilhado entre workers, com HTTP 429 e `Retry-After`. Geração, avaliação e importação passam pelo mesmo controle. O formulário individual permanece na tela em falhas, mantendo campos e imagem; o recibo permite repetir um envio sem duplicá-lo. Veja [limites, recuperação e operação](docs/OPERATIONS_2026_2.md).

A remoção da credencial SMTP do código não a revoga nem apaga o histórico Git. Ela precisa ser revogada/substituída pelo titular no provedor. SQLite e CSV foram removidos do rastreamento atual, preservando a base da hospedagem. As cópias históricas continuam acessíveis até um saneamento autorizado. Veja [o plano de limpeza e rotação](docs/HISTORY_CLEANUP_PLAN.md).


## Correção de CSRF e respostas da IA (2026.2)

O formulário consulta o token CSRF vigente em cada chamada; um bloqueio CSRF devolve JSON com código `csrf_invalido`, sem desativar o middleware de segurança. O navegador renova o token via `GET /app/api/csrf/` (mesma origem, sem cache) e tenta a operação uma única vez **somente** se o servidor rejeitou a primeira chamada por CSRF. Falhas de serviço, sessão ou rede não substituem o conteúdo já digitado. Respostas HTML inesperadas, 404, 405, 415, 502 e 503 são tratadas com mensagens legíveis sem tentar converter HTML em JSON. A rota de geração permanece protegida por CSRF e aceita apenas POST JSON.

A renovação de token não é garantia de funcionamento de serviços externos: é indispensável verificar logs, variáveis de ambiente de produção e disponibilidade do Gemini. A atualização do repositório não publica automaticamente no PythonAnywhere. Depois do backup e deploy, testar uma geração real supervisionada e confirmar o comportamento do token após abrir o formulário em várias abas. A homologação posterior inclui SDK novo, cotas globais, preservação do arquivo na submissão individual e remoção do banco/CSV da árvore atual. Rotação de segredos e limpeza histórica permanecem operações separadas, descritas no plano.

Veja também [registro de alterações](CHANGELOG.md). A versão executada pode ser conferida em `/app/api/version/`; a revisão vem de `RELEASE_REVISION` definida na hospedagem.
