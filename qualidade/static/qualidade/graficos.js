/* Painel gráfico: desenha gráficos a partir do JSON de agregados. Sem innerHTML: todo texto vem por textContent. */
(function () {
  "use strict";
  var PALETA = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#8C8C00", "#444444"];
  var TRACOS = [[], [6, 3], [2, 2], [8, 3, 2, 3]];
  var raiz = document.getElementById("graficos");
  if (!raiz || typeof Chart === "undefined") { return; }
  var reduzir = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function el(tag, props, filhos) {
    var n = document.createElement(tag);
    Object.keys(props || {}).forEach(function (k) {
      if (k === "texto") { n.textContent = props[k]; } else { n.setAttribute(k, props[k]); }
    });
    (filhos || []).forEach(function (f) { n.appendChild(f); });
    return n;
  }

  function mensagem(texto, papel) {
    raiz.appendChild(el("p", { texto: texto, role: papel || "status" }));
  }

  function formatar(v) {
    if (v === null || v === undefined) { return "—"; }
    return typeof v === "number" ? String(v).replace(".", ",") : String(v);
  }

  function tabela(spec) {
    var cab = el("tr", {}, spec.tabela.colunas.map(function (c) { return el("th", { scope: "col", texto: c }); }));
    var corpo = spec.tabela.linhas.map(function (linha) {
      return el("tr", {}, linha.map(function (v, i) {
        return i === 0 ? el("th", { scope: "row", texto: formatar(v) }) : el("td", { texto: formatar(v) });
      }));
    });
    var t = el("table", {}, [el("thead", {}, [cab]), el("tbody", {}, corpo)]);
    return el("details", { "class": "audit-grafico-tabela" }, [
      el("summary", { texto: "Ver como tabela" }),
      el("div", { "class": "audit-table-wrap" }, [t])
    ]);
  }

  function configuracao(spec, mostrarDetalhe) {
    var escalaValor = { title: { display: !!spec.eixo.titulo, text: spec.eixo.titulo || "" } };
    if (spec.eixo.min !== undefined) { escalaValor.min = spec.eixo.min; }
    if (spec.eixo.max !== undefined) { escalaValor.max = spec.eixo.max; }
    var opcoes = {
      responsive: true,
      maintainAspectRatio: false,
      animation: reduzir ? false : undefined,
      plugins: { legend: { display: spec.series.length > 1 || spec.tipo === "dispersao" } }
    };
    var cfg;
    if (spec.tipo === "dispersao") {
      cfg = {
        type: "scatter",
        data: {
          datasets: spec.series.map(function (s, i) {
            return {
              label: s.nome, data: s.pontos, backgroundColor: PALETA[i === 0 ? 0 : 3], borderColor: PALETA[i === 0 ? 0 : 3],
              pointStyle: i === 0 ? "circle" : "triangle", pointRadius: 6, pointHoverRadius: 8
            };
          })
        },
        options: Object.assign(opcoes, {
          scales: {
            x: { min: spec.eixo.x.min, max: spec.eixo.x.max, title: { display: true, text: spec.eixo.x.titulo } },
            y: escalaValor
          }
        })
      };
      cfg.options.plugins.tooltip = {
        callbacks: { label: function (c) { return c.raw.rotulo + ": p = " + formatar(c.raw.x) + "; r = " + formatar(c.raw.y); } }
      };
      return cfg;
    }
    var horizontal = spec.tipo === "barras" && spec.horizontal;
    var linhas = spec.tipo === "linhas";
    cfg = {
      type: linhas ? "line" : "bar",
      data: {
        labels: spec.rotulos,
        datasets: spec.series.map(function (s, i) {
          var cor = PALETA[i % PALETA.length];
          var d = { label: s.nome, data: s.valores, backgroundColor: cor, borderColor: cor };
          if (linhas) { d.borderDash = TRACOS[i % TRACOS.length]; d.spanGaps = true; d.pointRadius = 4; d.tension = 0; d.backgroundColor = cor; }
          return d;
        })
      },
      options: Object.assign(opcoes, {
        indexAxis: horizontal ? "y" : "x",
        scales: horizontal ? { x: escalaValor, y: { ticks: { autoSkip: false } } } : { y: escalaValor }
      })
    };
    if (Object.keys(spec.detalhes || {}).length) {
      cfg.options.onClick = function (evento, elementos) {
        if (!elementos.length) { return; }
        mostrarDetalhe(spec.rotulos[elementos[0].index]);
      };
      cfg.options.onHover = function (evento, elementos) {
        evento.native.target.style.cursor = elementos.length ? "pointer" : "default";
      };
    }
    return cfg;
  }

  function desenhar(spec) {
    var painel = el("div", { "class": "audit-grafico-detalhe", "aria-live": "polite" });
    var altura = spec.horizontal ? Math.max(260, 30 * spec.rotulos.length + 90) : 320;
    var canvas = el("canvas", { role: "img", "aria-label": spec.titulo + ". " + spec.descricao });
    var caixa = el("div", { "class": "audit-grafico-caixa" }, [canvas]);
    caixa.style.height = altura + "px";
    var cartao = el("section", { "class": "audit-section audit-grafico", "aria-labelledby": "t-" + spec.id }, [
      el("h2", { id: "t-" + spec.id, texto: spec.titulo }),
      el("p", { "class": "helptext", texto: spec.descricao }),
      caixa, painel, tabela(spec)
    ]);
    raiz.appendChild(cartao);
    function mostrarDetalhe(rotulo) {
      while (painel.firstChild) { painel.removeChild(painel.firstChild); }
      var itens = (spec.detalhes[rotulo] || []).map(function (t) { return el("li", { texto: t }); });
      painel.appendChild(el("h3", { texto: rotulo + " (" + itens.length + " questões)" }));
      painel.appendChild(el("ul", {}, itens));
    }
    new Chart(canvas, configuracao(spec, mostrarDetalhe));
  }

  fetch(raiz.dataset.url, { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (r) {
      if (!r.ok) { throw new Error("http " + r.status); }
      return r.json();
    })
    .then(function (dados) {
      dados.avisos.forEach(function (a) { mensagem(a, "alert"); });
      if (!dados.graficos.length) { mensagem("Ainda não há dados suficientes para gráficos neste semestre."); }
      dados.graficos.forEach(desenhar);
    })
    .catch(function () {
      mensagem("Não foi possível carregar os gráficos. Atualize a página; se persistir, avise a coordenação.", "alert");
    });
})();
