"""Critérios do Check List técnico-pedagógico (Manual de Elaboração de Provas UNIPÊ, Apêndice B).

Os critérios 23 a 26 (itens dissertativos) não entram: a plataforma só recebe itens objetivos.
"""

TODOS, UNICA, MULTIPLA, ASSERCAO = "TODOS", "UNICA", "MULTIPLA", "ASSERCAO"

CRITERIOS = (
    (
        1,
        TODOS,
        "O item possui texto base (contexto) que aborda o tema a ser explorado coerente com os objetivos de conhecimento estabelecidos no plano de ensino, abordando uma única situação-problema.",
    ),
    (
        2,
        TODOS,
        "O texto base está escrito de forma clara e precisa, apresentando apenas informações necessárias para solução do problema.",
    ),
    (3, TODOS, "Se utilizadas imagens no texto-base, estas são pertinentes e de boa qualidade."),
    (
        4,
        TODOS,
        "O enunciado oferece a instrução do que deverá ser realizado de forma clara, direta e precisa.",
    ),
    (5, TODOS, "As opções de resposta não são longas."),
    (6, TODOS, "As opções de resposta não utilizam palavras iguais às que aparecem no texto base."),
    (
        7,
        TODOS,
        "As opções de resposta estão dispostas de maneira lógica e padronizadas, obedecendo à forma trapezoidal.",
    ),
    (
        8,
        TODOS,
        "As opções de resposta não empregam termos como sempre, nunca, totalmente, absolutamente, nem falso, incorreto, não, errado, que levem à resposta correta por exclusão.",
    ),
    (9, TODOS, "As opções de resposta incorretas são plausíveis, sem indução de pegadinha."),
    (10, TODOS, "As referências são oriundas do acervo digital e físico da Biblioteca do Unipê."),
    (
        11,
        TODOS,
        "As publicações citadas não são de autoria do próprio elaborador, são de fonte confiável e seguem as normas da ABNT.",
    ),
    (
        12,
        TODOS,
        "Se o material do texto-base foi produzido pelo autor, isso foi informado (ex.: Elaboração do autor(a)).",
    ),
    (13, TODOS, "A classificação de Bloom foi informada."),
    (14, UNICA, "Apresenta opções de resposta coerentes com o texto base e o enunciado."),
    (15, UNICA, "As opções apresentam paralelismo sintático e semântico."),
    (
        16,
        UNICA,
        "As opções completam, de forma gramaticalmente correta, o enunciado, com coesão e coerência.",
    ),
    (
        17,
        MULTIPLA,
        "As afirmações têm estrutura sintática completa, significado próprio e são independentes entre si e do texto-base, sem serem excludentes.",
    ),
    (18, MULTIPLA, "Possui ao menos uma afirmação correta e uma incorreta."),
    (
        19,
        MULTIPLA,
        "A chave de respostas está dimensionada de modo que cada afirmação aparece o mesmo número de vezes que as demais e em ordem crescente.",
    ),
    (
        20,
        ASSERCAO,
        "As proposições a serem julgadas estão vinculadas ao contexto e aos objetos de conhecimento avaliados.",
    ),
    (21, ASSERCAO, "Apresenta duas afirmações com estrutura simples, com frases não longas demais."),
    (22, ASSERCAO, "Cada proposição pode ser analisada pelo estudante independentemente da outra."),
)

APLICACAO_POR_TIPO = {
    "RESPOSTA_UNICA": UNICA,
    "MULTIPLA_ESCOLHA": MULTIPLA,
    "ASSERCAO_RAZAO": ASSERCAO,
}
