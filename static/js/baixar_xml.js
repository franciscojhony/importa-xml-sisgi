// Página "Baixar XML": envia a planilha, inicia o download pelo consultadanfe.com e acompanha o andamento
(function () {
  const $ = id => document.getElementById(id);
  const fmt = n => Number(n).toLocaleString("pt-BR");
  const tempo = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  let totalLinhas = 0;

  // Guarda as últimas escolhas no navegador
  function guardar(k, v) { try { localStorage.setItem("baixar_" + k, v); } catch (e) {} }
  function ler(k) { try { return localStorage.getItem("baixar_" + k); } catch (e) { return null; } }

  function mostrarErro(msg) {
    $("bErro").textContent = msg || "";
    $("bErro").style.display = msg ? "block" : "none";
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

  /* ---------- Planilha ---------- */
  const area = $("bDrop"), seletor = $("bArquivo");
  area.onclick = () => seletor.click();
  area.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); seletor.click(); } };
  ["dragenter", "dragover"].forEach(ev => area.addEventListener(ev, e => { e.preventDefault(); area.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => area.addEventListener(ev, e => { e.preventDefault(); area.classList.remove("over"); }));
  area.addEventListener("drop", e => { if (e.dataTransfer.files[0]) enviarPlanilha(e.dataTransfer.files[0]); });
  seletor.onchange = () => {
    const arq = seletor.files[0];
    seletor.value = "";
    if (arq) enviarPlanilha(arq);
  };
  $("bTrocar").onclick = () => seletor.click();

  async function enviarPlanilha(arq) {
    mostrarErro("");
    $("bLendo").classList.remove("hidden");
    const dados = new FormData();
    dados.append("arquivo", arq);
    try {
      const d = await api("/api/baixar/planilha", { method: "POST", body: dados });
      totalLinhas = d.total;
      $("bPlanNome").textContent = d.nome;
      $("bPlanMeta").textContent = fmt(d.total) + " linhas de dados";
      $("bColuna").replaceChildren(...d.colunas.map(c => new Option(c, c)));
      $("bColuna").value = d.sugerida;
      mostrarInfoColuna(d);
      area.classList.add("hidden");
      $("bPlanInfo").classList.remove("hidden");
      atualizarResumo();
    } catch (e) { mostrarErro(e.message); }
    $("bLendo").classList.add("hidden");
  }
  function mostrarInfoColuna(d) {
    const pct = d.total ? Math.round(100 * d.validas / d.total) : 0;
    $("bColInfo").textContent = `${fmt(d.validas)} de ${fmt(d.total)} linhas têm chave válida (44 dígitos) — ${pct}%.`;
  }
  $("bColuna").onchange = async () => {
    try { mostrarInfoColuna(await api("/api/baixar/coluna?nome=" + encodeURIComponent($("bColuna").value))); }
    catch (e) { mostrarErro(e.message); }
  };
  function atualizarResumo() {
    if (!totalLinhas) return;
    const i = parseInt($("bInicio").value) || 1;
    const f = $("bFim").value ? Math.min(parseInt($("bFim").value), totalLinhas) : totalLinhas;
    const n = Math.max(f - i + 1, 0);
    $("bResumo").textContent = `Serão processadas as linhas ${fmt(i)} a ${fmt(f)} (${fmt(n)} notas). ` +
      "A linha 1 é a primeira nota — o cabeçalho não conta. Rode em lotes pequenos para evitar bloqueio do site.";
  }
  $("bInicio").oninput = $("bFim").oninput = atualizarResumo;

  /* ---------- Seletor de pastas ---------- */
  let pastaAtual = "", pastaPai = null;

  function itemPasta(texto, caminho) {
    const div = document.createElement("div");
    div.className = "item";
    div.textContent = texto;
    div.onclick = () => navegar(caminho);
    return div;
  }
  function juntar(pasta, nome) {
    const barra = pasta.includes("\\") ? "\\" : "/";
    return pasta.endsWith(barra) ? pasta + nome : pasta + barra + nome;
  }
  async function navegar(caminho) {
    try {
      const d = await api("/api/pastas?path=" + encodeURIComponent(caminho || ""));
      pastaAtual = d.path;
      pastaPai = d.pai;
      $("mCur").textContent = d.path;
      $("mUp").disabled = !d.pai;
      $("mSide").replaceChildren(...d.atalhos.map(a => itemPasta(a.nome, a.caminho)));
      $("mList").replaceChildren(...d.pastas.map(n => itemPasta("📁 " + n, juntar(d.path, n))));
      if (!d.pastas.length) $("mList").textContent = "Nenhuma subpasta.";
    } catch (e) { alert(e.message); }
  }
  const fecharSeletor = () => $("modalPasta").classList.remove("on");
  document.addEventListener("keydown", e => {  // Esc fecha a janela de pastas
    if (e.key === "Escape" && $("modalPasta").classList.contains("on")) fecharSeletor();
  });

  const abrirJanelaPropria = () => { $("modalPasta").classList.add("on"); navegar($("bPasta").value); };

  // Procurar…: abre a janela "Selecionar pasta" do Windows; se ela não abrir, usa a janela própria
  $("btnBPasta").onclick = async () => {
    const botao = $("btnBPasta");
    botao.disabled = true;
    try {
      const r = await fetch("/api/pastas/escolher", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({  // inicial = pasta do campo; x, y = onde está o navegador (para abrir no mesmo monitor)
          inicial: $("bPasta").value,
          x: Math.round(window.screenX + window.outerWidth / 2 - 300),
          y: Math.round(window.screenY + window.outerHeight / 4)
        })
      });
      const d = await r.json().catch(() => ({}));
      if (r.status === 409) return mostrarErro(d.erro);
      if (!r.ok) return abrirJanelaPropria();
      if (d.path) { $("bPasta").value = d.path; guardar("pasta", d.path); }
    } catch (e) { abrirJanelaPropria(); }
    finally { botao.disabled = false; }
  };
  $("mUp").onclick = () => pastaPai && navegar(pastaPai);
  $("mCancel").onclick = fecharSeletor;
  $("mOk").onclick = () => { $("bPasta").value = pastaAtual; guardar("pasta", pastaAtual); fecharSeletor(); };
  $("mNew").onclick = async () => {
    const nome = prompt("Nome da nova pasta:");
    if (!nome) return;
    try { navegar((await post("/api/pastas/nova", { path: pastaAtual, nome })).path); }
    catch (e) { alert(e.message); }
  };
  $("bPasta").onchange = () => guardar("pasta", $("bPasta").value);

  /* ---------- Andamento (consulta o servidor a cada 1 segundo) ---------- */
  const SITUACAO = {
    ocioso: ["Aguardando", ""], rodando: ["Em execução", ""], parando: ["Parando…", "warn"],
    concluido: ["Concluído", "ok"], parado: ["Interrompido", "warn"], erro: ["Erro", "err"]
  };
  let desde = 0, timer = null, consultando = false;

  function acompanhar() {
    desde = 0;
    $("bConsole").replaceChildren();
    $("bProg").classList.remove("hidden");
    clearInterval(timer);
    timer = setInterval(consultar, 1000);
    consultar();
  }

  async function consultar() {
    if (consultando) return;  // a resposta anterior ainda não chegou
    consultando = true;
    try { mostrarAndamento(await api("/api/baixar/status?desde=" + desde)); }
    catch (e) { /* servidor reiniciando: tenta de novo no próximo segundo */ }
    finally { consultando = false; }
  }

  function mostrarAndamento(d) {
    const con = $("bConsole");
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
    $("bStatus").textContent = (d.simulado && d.status !== "ocioso" ? "Simulação · " : "") + nome;
    $("bStatus").className = "pill " + classe;
    $("bProc").textContent = fmt(d.processadas);
    $("bTotal").textContent = fmt(d.total);
    $("bOk").textContent = fmt(d.baixadas);
    $("bEx").textContent = fmt(d.existentes);
    $("bInv").textContent = fmt(d.invalidas);
    $("bFal").textContent = fmt(d.falhas.length);
    $("bTempo").textContent = tempo(d.decorrido);
    $("bBarra").style.width = (d.total ? Math.min(100, 100 * d.processadas / d.total) : 0) + "%";

    const rodando = d.status === "rodando" || d.status === "parando";
    $("bRun").disabled = rodando;
    $("bStop").classList.toggle("hidden", !rodando);
    $("bStop").disabled = d.status === "parando";
    $("bAbrir").classList.toggle("hidden", !d.pasta || d.simulado);

    $("bFailsBox").classList.toggle("hidden", !d.falhas.length);
    $("bFailsBody").replaceChildren(...d.falhas.map(f => {
      const tr = document.createElement("tr");
      [f.linha, f.chave, f.erro].forEach(texto => { tr.insertCell().textContent = texto; });
      return tr;
    }));

    if (!rodando) clearInterval(timer);
  }

  /* ---------- Botões ---------- */
  $("bRun").onclick = async () => {
    mostrarErro("");
    if ($("bPlanInfo").classList.contains("hidden")) return mostrarErro("Escolha a planilha primeiro.");
    $("bRun").disabled = true;
    try {
      await post("/api/baixar/iniciar", {
        coluna: $("bColuna").value, inicio: $("bInicio").value, fim: $("bFim").value,
        pasta: $("bPasta").value, simular: $("bSimular").checked,
        opcoes: {
          pausa_min: $("oPmin").value, pausa_max: $("oPmax").value, lote_pausa_longa: $("oLote").value,
          pausa_longa_min: $("oLmin").value, pausa_longa_max: $("oLmax").value,
          tempo_max_download: $("oTmax").value
        }
      });
      guardar("inicio", $("bInicio").value);
      guardar("fim", $("bFim").value);
      guardar("pasta", $("bPasta").value);
      acompanhar();
      $("bProg").scrollIntoView({ behavior: "smooth" });
    } catch (e) {
      $("bRun").disabled = false;
      mostrarErro(e.message);
    }
  };
  $("bStop").onclick = async () => {
    $("bStop").disabled = true;
    try { await post("/api/baixar/parar"); } catch (e) { mostrarErro(e.message); }
  };
  $("bAbrir").onclick = () => post("/api/baixar/abrir-pasta").catch(e => mostrarErro(e.message));
  $("bCopiar").onclick = () => {
    const chaves = [...$("bFailsBody").rows].map(tr => tr.cells[1].textContent).join("\n");
    navigator.clipboard.writeText(chaves).then(() => {
      $("bCopiar").textContent = "Copiado!";
      setTimeout(() => { $("bCopiar").textContent = "Copiar chaves"; }, 1500);
    });
  };

  /* ---------- Ao abrir a página ---------- */
  (async () => {
    const i = ler("inicio"), f = ler("fim");
    if (i) $("bInicio").value = i;
    if (f) $("bFim").value = f;
    const p = ler("pasta");
    if (p) $("bPasta").value = p;
    else try { $("bPasta").value = juntar((await api("/api/pastas")).path, "xmls_baixados"); } catch (e) {}
    try {  // reata a um download em andamento (ex.: página recarregada)
      const d = await api("/api/baixar/status");
      if (d.status !== "ocioso") acompanhar();
    } catch (e) {}
  })();
})();
