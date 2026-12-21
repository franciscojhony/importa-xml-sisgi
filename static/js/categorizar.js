// Página "Categorizar": planilha de palavras-chave, categorização no SISGI e acompanhamento
(function () {
  const $ = id => document.getElementById(id);
  const fmt = n => Number(n).toLocaleString("pt-BR");
  const tempo = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  const esc = t => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;");

  // Guarda as últimas escolhas no navegador
  function guardar(k, v) { try { localStorage.setItem("categorizar_" + k, v); } catch (e) {} }
  function ler(k) { try { return localStorage.getItem("categorizar_" + k); } catch (e) { return null; } }

  function mostrarErro(msg) {
    $("cErro").textContent = msg || "";
    $("cErro").style.display = msg ? "block" : "none";
  }

  // Chama uma rota do Flask e devolve o JSON (ou lança o erro que ela informou)
  async function api(url, opcoes) {
    const r = await fetch(url, opcoes);
    let d = {};
    try { d = await r.json(); } catch (e) {}
    if (!r.ok) throw new Error(d.erro || ("Erro " + r.status));
    return d;
  }
  const post = (url, dados) => api(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados || {})
  });

  /* ---------- Janela de ajuda do card "2. Quais itens" ---------- */
  const ajuda = $("ajudaItens");
  const fecharAjuda = () => ajuda.classList.remove("on");
  $("cAjudaItens").onclick = () => { ajuda.classList.add("on"); $("ajudaItensOk").focus(); };
  $("ajudaItensOk").onclick = fecharAjuda;
  ajuda.addEventListener("click", e => { if (e.target === ajuda) fecharAjuda(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && ajuda.classList.contains("on")) fecharAjuda(); });

  /* ---------- Planilha: conferir, abrir e testar ---------- */
  async function conferirPlanilha() {
    mostrarErro("");
    try {
      const d = await post("/api/cat/testar");
      $("cFileMeta").textContent = `na pasta do programa · ${fmt(d.regras)} palavras-chave ativas` +
        (d.n_avisos ? ` · ${d.n_avisos} linha(s) com problema` : "");
      $("cPlanInfo").innerHTML = d.n_avisos
        ? `<span style="color:var(--warn)">${d.n_avisos} linha(s) com problema:</span><br>` + d.avisos.map(esc).join("<br>")
        : "Planilha conferida: nenhum problema encontrado. Para acrescentar regras: use “Nova palavra-chave” abaixo ou Abrir no Excel (editar, salvar, fechar e Conferir).";
    } catch (e) {
      $("cPlanInfo").textContent = "";
      mostrarErro(e.message);
    }
  }
  $("cConferir").onclick = () => { conferirPlanilha(); carregarCategorias(); };
  $("cAbrirPlan").onclick = () => post("/api/cat/abrir").catch(e => mostrarErro(e.message));

  $("cTestar").onclick = async () => {
    mostrarErro("");
    const desc = $("cTeste").value.trim();
    if (!desc) return;
    try {
      const r = (await post("/api/cat/testar", { descricao: desc })).resultado;
      $("cTesteRes").innerHTML = (r
        ? `✔ <b>${esc(r.categoria || "(categoria pela subcategoria)")}</b> › <b>${esc(r.subcategoria)}</b><br>pela palavra-chave “${esc(r.palavra)}” (linha ${r.linha} da planilha)`
        : "✖ Nenhuma palavra-chave reconhece esta descrição — o item ficaria sem categoria.")
        + ' · <button type="button" class="link-btn" id="cUsarForm">usar no formulário “Nova palavra-chave”</button>';
      $("cUsarForm").onclick = () => { $("cNovaPalavra").value = desc.toUpperCase(); $("cNovaPalavra").focus(); };
    } catch (e) { mostrarErro(e.message); }
  };
  $("cTeste").onkeydown = e => { if (e.key === "Enter") $("cTestar").click(); };

  /* ---------- Nova palavra-chave (grava na planilha) ---------- */
  let arvoreCat = {};

  function opcao(texto, valor) {
    const o = document.createElement("option");
    o.textContent = texto;
    o.value = valor === undefined ? texto : valor;
    return o;
  }
  async function carregarCategorias() {
    try {
      arvoreCat = (await api("/api/cat/categorias")).arvore || {};
      const atual = $("cNovaCat").value;
      $("cNovaCat").replaceChildren(opcao("— escolha —", ""), ...Object.keys(arvoreCat).map(c => opcao(c)));
      $("cNovaCat").value = arvoreCat[atual] ? atual : "";
      montarSubs();
    } catch (e) { $("cNovaRes").textContent = "Não consegui ler as categorias da planilha: " + e.message; }
  }
  function montarSubs() {
    const subs = arvoreCat[$("cNovaCat").value] || [];
    $("cNovaSub").disabled = !subs.length;
    $("cNovaSub").replaceChildren(subs.length
      ? opcao("— escolha —", "")
      : opcao("— escolha a categoria —", ""), ...subs.map(s => opcao(s)));
  }
  $("cNovaCat").onchange = montarSubs;

  $("cNovaAdd").onclick = async () => {
    const palavra = $("cNovaPalavra").value.trim(), categoria = $("cNovaCat").value, subcategoria = $("cNovaSub").value;
    const res = $("cNovaRes");
    if (!palavra || !categoria || !subcategoria) {
      res.innerHTML = '<span style="color:var(--warn)">Preencha a palavra-chave, a categoria e a subcategoria.</span>';
      return;
    }
    $("cNovaAdd").disabled = true;
    try {
      const d = await post("/api/cat/regra", { palavra, categoria, subcategoria, observacao: $("cNovaObs").value });
      if (d.existe) {
        const x = d.existe;
        res.innerHTML = `<span style="color:var(--warn)">Esta palavra-chave já existe na linha ${x.linha}` +
          (x.ativa ? "" : " (<b>desativada</b>)") + `: <b>${esc(x.categoria || "")}</b> › <b>${esc(x.subcategoria || "")}</b>. ` +
          "Nada foi gravado. Para mudar essa linha, use Abrir no Excel.</span>";
      } else {
        res.innerHTML = `<span style="color:var(--ok)">✔ Linha ${d.linha} adicionada: <b>${esc(palavra.toUpperCase())}</b> → ${esc(categoria)} › ${esc(subcategoria)}.</span>`;
        $("cNovaPalavra").value = "";
        $("cNovaObs").value = "";
        conferirPlanilha();
        if ($("cTeste").value.trim()) $("cTestar").click();
      }
    } catch (e) { res.innerHTML = `<span style="color:var(--err)">${esc(e.message)}</span>`; }
    $("cNovaAdd").disabled = false;
  };
  $("cNovaPalavra").onkeydown = e => { if (e.key === "Enter") $("cNovaAdd").click(); };

  $("cFiltro").onchange = () => $("cAvisoTodas").classList.toggle("hidden", $("cFiltro").value !== "todas");

  /* ---------- Andamento (consulta o servidor a cada 1 segundo) ---------- */
  const SITUACAO = {
    ocioso: ["Aguardando", ""], rodando: ["Em execução", ""], parando: ["Parando…", "warn"],
    concluido: ["Concluído", "ok"], parado: ["Interrompido", "warn"], erro: ["Erro", "err"]
  };
  let desde = 0, timer = null, consultando = false;

  function acompanhar() {
    desde = 0;
    $("cConsole").replaceChildren();
    $("cProg").classList.remove("hidden");
    clearInterval(timer);
    timer = setInterval(consultar, 1000);
    consultar();
  }

  async function consultar() {
    if (consultando) return;  // a resposta anterior ainda não chegou
    consultando = true;
    try { mostrarAndamento(await api("/api/cat/status?desde=" + desde)); }
    catch (e) { /* servidor reiniciando: tenta de novo no próximo segundo */ }
    finally { consultando = false; }
  }

  function mostrarAndamento(d) {
    const con = $("cConsole");
    const noFim = con.scrollTop + con.clientHeight >= con.scrollHeight - 30;
    d.logs.forEach(l => {
      const linha = document.createElement("div"), hora = document.createElement("span");
      linha.className = l.n;
      hora.className = "t";
      hora.textContent = l.t;
      linha.append(hora, l.m);
      con.appendChild(linha);
    });
    desde = d.n;
    if (noFim) con.scrollTop = con.scrollHeight;

    const [nome, classe] = SITUACAO[d.status] || [d.status, ""];
    $("cStatus").textContent = (d.simulado && d.status !== "ocioso" ? "Simulação · " : "") + nome;
    $("cStatus").className = "pill " + classe;
    $("cProc").textContent = fmt(d.processadas);
    $("cTotal").textContent = fmt(d.total);
    $("cOk").textContent = fmt(d.baixadas);
    $("cOkTxt").textContent = d.simulado ? "seriam gravados" : "gravados";
    $("cEx").textContent = fmt(d.existentes);
    $("cInv").textContent = fmt(d.invalidas);
    $("cCor").textContent = fmt(d.corretos || 0);
    $("cFal").textContent = fmt(d.falhas.length);
    $("cTempo").textContent = tempo(d.decorrido);
    $("cBarra").style.width = (d.total ? Math.min(100, 100 * d.processadas / d.total) : 0) + "%";

    const rodando = d.status === "rodando" || d.status === "parando";
    $("cRun").disabled = rodando;
    $("cStop").classList.toggle("hidden", !rodando);
    $("cStop").disabled = d.status === "parando";
    $("cRel").classList.toggle("hidden", !d.relatorio);
    $("cAbrir").classList.toggle("hidden", !d.relatorio);

    $("cFailsBox").classList.toggle("hidden", !d.falhas.length);
    $("cFailsBody").replaceChildren(...d.falhas.map(f => {
      const tr = document.createElement("tr");
      [f.linha, f.chave, f.erro].forEach(texto => { tr.insertCell().textContent = texto; });
      return tr;
    }));

    if (!rodando) clearInterval(timer);
  }

  /* ---------- Botões ---------- */
  $("cRun").onclick = async () => {
    mostrarErro("");
    const simular = $("cSimular").checked, todas = $("cFiltro").value === "todas";
    if (!simular && !confirm((todas ? "ATENÇÃO: a categoria de itens JÁ CONFERIDOS será trocada quando for diferente da planilha.\n\n" : "") +
        "Gravar as categorias no SISGI?\n\nSe ainda não conferiu, rode antes com \"Apenas simular\" e veja o relatório.")) return;
    $("cRun").disabled = true;
    try {
      await post("/api/cat/iniciar", {
        url: $("cUrl").value, filtro: $("cFiltro").value, busca: $("cBusca").value, mes: $("cMes").value,
        lotacao: $("cLotacao").value, limite: $("cLimite").value, simular
      });
      guardar("url", $("cUrl").value);
      $("cRel").classList.add("hidden");
      acompanhar();
      $("cProg").scrollIntoView({ behavior: "smooth" });
    } catch (e) {
      $("cRun").disabled = false;
      mostrarErro(e.message);
    }
  };
  $("cStop").onclick = async () => {
    $("cStop").disabled = true;
    try { await post("/api/cat/parar"); } catch (e) { mostrarErro(e.message); }
  };
  $("cRel").onclick = () => post("/api/cat/abrir", { qual: "relatorio" }).catch(e => mostrarErro(e.message));
  $("cAbrir").onclick = () => post("/api/cat/abrir", { qual: "pasta" }).catch(e => mostrarErro(e.message));

  /* ---------- Ao abrir a página ---------- */
  (async () => {
    // endereço: o último usado aqui, senão o da página Importar XML, senão o padrão que vem do Flask
    let url = null;
    try { url = ler("url") || localStorage.getItem("importar_url"); } catch (e) {}
    if (url) $("cUrl").value = url;
    conferirPlanilha();
    carregarCategorias();
    try {  // reata a uma categorização em andamento (ex.: página recarregada)
      const d = await api("/api/cat/status");
      if (d.status !== "ocioso") acompanhar();
    } catch (e) {}
  })();
})();
