// Página "Importar XML": envia os XMLs, inicia a importação no SISGI e acompanha o andamento
(function () {
  const $ = id => document.getElementById(id);
  const fmt = n => Number(n).toLocaleString("pt-BR");
  const tempo = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

  // Guarda as últimas escolhas no navegador
  function guardar(k, v) { try { localStorage.setItem("importar_" + k, v); } catch (e) {} }
  function ler(k) { try { return localStorage.getItem("importar_" + k); } catch (e) { return null; } }

  function mostrarErro(msg) {
    $("iErro").textContent = msg || "";
    $("iErro").style.display = msg ? "block" : "none";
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

  /* ---------- Escolher ou arrastar os XMLs ---------- */
  const area = $("iDrop"), seletor = $("iFiles");
  area.onclick = () => seletor.click();
  area.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); seletor.click(); } };
  ["dragenter", "dragover"].forEach(ev => area.addEventListener(ev, e => { e.preventDefault(); area.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => area.addEventListener(ev, e => { e.preventDefault(); area.classList.remove("over"); }));
  area.addEventListener("drop", e => { if (e.dataTransfer.files.length) enviarXmls([...e.dataTransfer.files]); });
  seletor.onchange = () => {
    const arquivos = [...seletor.files];
    seletor.value = "";
    if (arquivos.length) enviarXmls(arquivos);
  };
  $("iFilesMais").onclick = () => seletor.click();

  async function enviarXmls(arquivos) {
    mostrarErro("");
    $("iEnviando").classList.remove("hidden");
    const dados = new FormData();
    dados.append("pasta", $("iPasta").value);
    arquivos.forEach(a => dados.append("arquivos", a));
    try {
      const d = await api("/api/sisgi/xmls", { method: "POST", body: dados });
      $("iPasta").value = d.pasta;
      guardar("pasta", d.pasta);
      $("iFilesNome").textContent = `${fmt(d.salvos)} XML(s) copiado(s)`;
      $("iFilesMeta").textContent = `A pasta tem ${fmt(d.total)} XML(s).` +
        (d.n_ignorados ? ` ${d.n_ignorados} arquivo(s) ignorado(s) (não são .xml).` : "");
      area.classList.add("hidden");
      $("iFilesInfo").classList.remove("hidden");
    } catch (e) { mostrarErro(e.message); }
    $("iEnviando").classList.add("hidden");
  }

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

  const abrirJanelaPropria = () => { $("modalPasta").classList.add("on"); navegar($("iPasta").value); };

  // Procurar…: abre a janela "Selecionar pasta" do Windows; se ela não abrir, usa a janela própria
  $("btnIPasta").onclick = async () => {
    const botao = $("btnIPasta");
    botao.disabled = true;
    try {
      const r = await fetch("/api/pastas/escolher", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({  // inicial = pasta do campo; x, y = onde está o navegador (para abrir no mesmo monitor)
          inicial: $("iPasta").value,
          x: Math.round(window.screenX + window.outerWidth / 2 - 300),
          y: Math.round(window.screenY + window.outerHeight / 4)
        })
      });
      const d = await r.json().catch(() => ({}));
      if (r.status === 409) return mostrarErro(d.erro);
      if (!r.ok) return abrirJanelaPropria();
      if (d.path) { $("iPasta").value = d.path; guardar("pasta", d.path); }
    } catch (e) { abrirJanelaPropria(); }
    finally { botao.disabled = false; }
  };
  $("mUp").onclick = () => pastaPai && navegar(pastaPai);
  $("mCancel").onclick = fecharSeletor;
  $("mOk").onclick = () => { $("iPasta").value = pastaAtual; guardar("pasta", pastaAtual); fecharSeletor(); };
  $("mNew").onclick = async () => {
    const nome = prompt("Nome da nova pasta:");
    if (!nome) return;
    try { navegar((await post("/api/pastas/nova", { path: pastaAtual, nome })).path); }
    catch (e) { alert(e.message); }
  };
  $("iPasta").onchange = () => guardar("pasta", $("iPasta").value);

  /* ---------- Andamento (consulta o servidor a cada 1 segundo) ---------- */
  const SITUACAO = {
    ocioso: ["Aguardando", ""], rodando: ["Em execução", ""], parando: ["Parando…", "warn"],
    concluido: ["Concluído", "ok"], parado: ["Interrompido", "warn"], erro: ["Erro", "err"]
  };
  let desde = 0, timer = null, consultando = false;

  function acompanhar() {
    desde = 0;
    $("iConsole").replaceChildren();
    $("iProg").classList.remove("hidden");
    clearInterval(timer);
    timer = setInterval(consultar, 1000);
    consultar();
  }

  async function consultar() {
    if (consultando) return;  // a resposta anterior ainda não chegou
    consultando = true;
    try { mostrarAndamento(await api("/api/sisgi/status?desde=" + desde)); }
    catch (e) { /* servidor reiniciando: tenta de novo no próximo segundo */ }
    finally { consultando = false; }
  }

  function mostrarAndamento(d) {
    const con = $("iConsole");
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
    $("iStatus").textContent = (d.simulado && d.status !== "ocioso" ? "Simulação · " : "") + nome;
    $("iStatus").className = "pill " + classe;
    $("iProc").textContent = fmt(d.processadas);
    $("iTotal").textContent = fmt(d.total);
    $("iOk").textContent = fmt(d.baixadas);
    $("iEx").textContent = fmt(d.existentes);
    $("iInv").textContent = fmt(d.invalidas);
    $("iFal").textContent = fmt(d.falhas.length);
    $("iTempo").textContent = tempo(d.decorrido);
    $("iBarra").style.width = (d.total ? Math.min(100, 100 * d.processadas / d.total) : 0) + "%";

    const rodando = d.status === "rodando" || d.status === "parando";
    $("iRun").disabled = rodando;
    $("iStop").classList.toggle("hidden", !rodando);
    $("iStop").disabled = d.status === "parando";
    $("iAbrir").classList.toggle("hidden", !d.pasta || d.simulado);

    $("iFailsBox").classList.toggle("hidden", !d.falhas.length);
    $("iFailsBody").replaceChildren(...d.falhas.map(f => {
      const tr = document.createElement("tr");
      [f.linha, f.chave, f.erro].forEach(texto => { tr.insertCell().textContent = texto; });
      return tr;
    }));

    if (!rodando) clearInterval(timer);
  }

  /* ---------- Botões ---------- */
  $("iRun").onclick = async () => {
    mostrarErro("");
    $("iRun").disabled = true;
    try {
      await post("/api/sisgi/iniciar", {
        pasta: $("iPasta").value, url: $("iUrl").value, mes: $("iMes").value,
        limite: $("iLimite").value, lote: $("iLote").value,
        simular: $("iSimular").checked, reenviar: $("iReenviar").checked
      });
      guardar("pasta", $("iPasta").value);
      guardar("url", $("iUrl").value);
      acompanhar();
      $("iProg").scrollIntoView({ behavior: "smooth" });
    } catch (e) {
      $("iRun").disabled = false;
      mostrarErro(e.message);
    }
  };
  $("iStop").onclick = async () => {
    $("iStop").disabled = true;
    try { await post("/api/sisgi/parar"); } catch (e) { mostrarErro(e.message); }
  };
  $("iAbrir").onclick = () => post("/api/abrir-pasta").catch(e => mostrarErro(e.message));

  /* ---------- Ao abrir a página ---------- */
  (async () => {
    let pastaDownload = "";
    try { pastaDownload = localStorage.getItem("baixar_pasta") || ""; } catch (e) {}
    $("iPasta").value = ler("pasta") || pastaDownload;  // sem pasta salva: a da página Baixar XML
    $("iUrl").value = ler("url") || $("iUrl").value;  // o endereço padrão vem do Flask
    try {  // reata a uma importação em andamento (ex.: página recarregada)
      const d = await api("/api/sisgi/status");
      if (d.status !== "ocioso") acompanhar();
    } catch (e) {}
  })();
})();
