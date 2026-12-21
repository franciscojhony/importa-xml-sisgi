"""
Categorização das despesas no SISGI (página "Categorizar").

Migrado do projeto baixador-xml-local (aba "3 - Categorizar no SISGI").
Abre uma janela real do Google Chrome (Selenium), a pessoa faz o login e o
programa lê os itens das notas, escolhe a categoria e a subcategoria pela
planilha de palavras-chave (categorias_despesas.xlsx, na pasta do programa)
e grava pelo próprio SISGI. Cada execução gera um relatório Excel em
relatorios_categorizacao/.

As rotas ficam no Blueprint "categorizacao", ligado no app.py.
"""
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode

from flask import Blueprint, jsonify, request

from categorizador import (Dicionario, PlanilhaAberta, adicionar_regra, atualizar_listas,
                           caminho_padrao, listar_categorias)
from importacao_sisgi import TRABALHOS, Job, criar_driver, ocupado

categorizacao = Blueprint("categorizacao", __name__, url_prefix="/api/cat")

BASE = Path(__file__).resolve().parent
PASTA_RELATORIOS = BASE / "relatorios_categorizacao"
PLANILHA_REGRAS = caminho_padrao(BASE)  # sempre a planilha da pasta do programa
FILTROS_CAT = {"sem": "Sem categoria", "sem_sub": "Sem subcategoria", "sugerida": "Sugeridas (a conferir)",
               "todas": "Todos os itens (a planilha corrige os diferentes)"}

CAT = Job()
CAT.relatorio = ""
CAT.corretos = 0
TRABALHOS.append(CAT)
_DIC_CACHE = {}


def logc(msg, nivel="info"):
    with CAT.lock:
        if len(CAT.logs) < 50000:
            CAT.logs.append({"t": time.strftime("%H:%M:%S"), "n": nivel, "m": msg})


def carregar_dicionario(caminho):
    """Lê a planilha de palavras-chave (relê só se o arquivo mudou)."""
    p = Path(caminho)
    if not p.is_file():
        raise ValueError(f"Planilha não encontrada: {caminho}")
    chave = (str(p.resolve()), p.stat().st_mtime)
    if chave not in _DIC_CACHE:
        _DIC_CACHE.clear()
        try:
            _DIC_CACHE[chave] = Dicionario.carregar(p)
        except PermissionError:
            raise ValueError("Não consegui abrir a planilha. Feche-a no Excel e tente de novo.")
    return _DIC_CACHE[chave]


# --------------------------------------------------------------------------- #
# Scripts executados dentro da janela do Chrome (mesma sessão do login)
# --------------------------------------------------------------------------- #
# Lê uma página da lista de despesas e devolve os itens da tabela
JS_LER_PAGINA = r"""
const url = arguments[0], done = arguments[arguments.length - 1];
fetch(url, {credentials: 'same-origin'}).then(r => r.text()).then(t => {
  const doc = new DOMParser().parseFromString(t, 'text/html');
  // A página tem mais de uma tabela com a classe table_despesas (a do modal vem antes da lista),
  // por isso as linhas são localizadas pelo formulário de categoria de cada item.
  if (!doc.querySelector('.contador_registros')) return done({erro: 'A lista de despesas não apareceu (a sessão do SISGI pode ter expirado).'});
  const sel = s => { const o = s && (s.querySelector('option[selected]')); return o ? o.value : ''; };
  const itens = [];
  doc.querySelectorAll('form.form_categoria_despesa').forEach(f => {
    const tr = f.closest('tr'); if (!tr || !f.querySelector('[name=id_despesa]')) return;
    const td = tr.children;
    if (td.length < 9) return;
    itens.push({id: f.querySelector('[name=id_despesa]').value, token: f.querySelector('[name=token]').value,
      escola: td[1].textContent.trim(), nota: td[2].textContent.trim().split(/\s+/)[0], emissao: td[3].textContent.trim(),
      descricao: td[4].textContent.trim(), valor: td[7].textContent.trim(),
      cat: sel(f.querySelector('.select_categoria')), sub: sel(f.querySelector('.select_subcategoria')),
      sugerida: tr.classList.contains('linha_sugerida')});
  });
  const c = doc.querySelector('.contador_registros strong');
  done({itens: itens, total: c ? parseInt(c.textContent.replace(/\D/g, ''), 10) : null});
}).catch(e => done({erro: 'Falha ao ler a lista: ' + e}));
"""

# Grava um lote pela mesma ação que o SISGI usa no modal de categorização (categorizar_lote)
JS_GRAVAR_LOTE = r"""
const url = arguments[0], itens = arguments[1], done = arguments[arguments.length - 1];
const dados = new FormData();
dados.append('acao', 'categorizar_lote');
dados.append('itens_json', JSON.stringify(itens));
const meta = document.querySelector('meta[name="csrf-token"]');
const h = meta ? {'X-CSRF-Token': meta.content} : {};
fetch(url, {method: 'POST', body: dados, headers: h, credentials: 'same-origin'})
  .then(r => r.text().then(t => ({status: r.status, t: t})))
  .then(({status, t}) => { try { done(Object.assign({status: status}, JSON.parse(t))); }
                           catch (e) { done({status: status, erro: 'Resposta inesperada do SISGI (sessão expirada?).'}); } })
  .catch(e => done({erro: 'Falha de comunicação: ' + e}));
"""

# Categorias e subcategorias que o SISGI mostra na tela (nomes e ids)
JS_ARVORE = r"""
const cats = {};
document.querySelectorAll('#categoria option').forEach(o => { if (/^\d+$/.test(o.value)) cats[o.value] = o.textContent.trim(); });
const el = document.getElementById('dadosSubcategoriasJson');
return {cats: cats, subs: el ? JSON.parse(el.textContent) : null};
"""


def aguardar_lista_despesas(driver, tempo):
    """Espera a pessoa fazer o login até a lista de despesas aparecer."""
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    vistos = set()

    def pronto(d):
        if CAT.stop.is_set():
            return True
        try:
            return bool(d.find_elements(By.ID, "btnAbrirImportarXml"))
        except Exception:  # noqa: BLE001  (alert aberto na tela)
            try:
                txt = d.switch_to.alert.text
                if txt not in vistos:
                    vistos.add(txt)
                    logc(f"(alerta do site: {txt!r} — clique OK na janela)", "aviso")
            except Exception:  # noqa: BLE001
                pass
            return False
    WebDriverWait(driver, tempo, poll_frequency=1).until(pronto)


# --------------------------------------------------------------------------- #
# Relatório Excel
# --------------------------------------------------------------------------- #
COLUNAS_RELATORIO = [
    "ID LANC", "ESCOLA", "NOTA", "EMISSÃO", "DESCRIÇÃO DO PRODUTO", "V. TOTAL", "CATEGORIA ATUAL",
    "SUBCATEGORIA ATUAL", "SITUAÇÃO NO SISGI", "PALAVRA-CHAVE", "LINHA NA PLANILHA", "CATEGORIA",
    "SUBCATEGORIA", "RESULTADO"]


def salvar_relatorio_cat(linhas, cfg):
    """Abas RESUMO (resultados e filtros usados), ITENS (item por item) e SEM REGRA."""
    import openpyxl

    PASTA_RELATORIOS.mkdir(exist_ok=True)
    nome = f"categorizacao_{time.strftime('%Y%m%d_%H%M%S')}{'_SIMULACAO' if cfg['simular'] else ''}.xlsx"
    caminho = PASTA_RELATORIOS / nome

    resumo = sorted(Counter(l[-1] for l in linhas).items())
    sem = Counter(l[4] for l in linhas if str(l[-1]).startswith("Sem regra"))
    sem = sorted(sem.items(), key=lambda x: (-x[1], x[0]))
    filtros = [
        ("Itens", FILTROS_CAT.get(cfg["filtro"], cfg["filtro"])),
        ("Descrição contém", cfg["busca"] or "(qualquer)"),
        ("Mês", f"{cfg['mes'][5:]}/{cfg['mes'][:4]}" if cfg["mes"] else "(todos os meses)"),
        ("Escola", cfg["lotacao"] or "(todas)"),
        ("Limite", cfg["limite"] or "(sem limite)"),
        ("Modo", "Simulação (nada gravado)" if cfg["simular"] else "Gravação"),
    ]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RESUMO"
    ws.append(["RESULTADO", "ITENS", None, "FILTRO USADO", "VALOR"])
    for i in range(max(len(resumo), len(filtros))):
        r = resumo[i] if i < len(resumo) else (None, None)
        f = filtros[i] if i < len(filtros) else (None, None)
        ws.append([r[0], r[1], None, f[0], f[1]])
    ws = wb.create_sheet("ITENS")
    ws.append(COLUNAS_RELATORIO)
    for l in linhas:
        ws.append(l)
    ws = wb.create_sheet("SEM REGRA")
    ws.append(["DESCRIÇÃO DO PRODUTO", "ITENS"])
    for desc, n in sem:
        ws.append([desc, n])

    for ws in wb.worksheets:
        ws.freeze_panes = "A2"
        for col in ws.columns:
            larg = max(len(str(c.value or "")) for c in list(col)[:300])
            ws.column_dimensions[col[0].column_letter].width = min(max(larg + 2, 9), 60)
        if ws.max_row > 1 and ws.title != "RESUMO":
            ws.auto_filter.ref = ws.dimensions
    wb.save(caminho)
    return str(caminho)


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #
def executar_categorizacao(cfg, dic):
    base = cfg["url"].split("?")[0].split("#")[0]
    logc("Abrindo o Google Chrome… (não feche a janela que vai aparecer)")
    PASTA_RELATORIOS.mkdir(exist_ok=True)
    try:
        driver = criar_driver(str(PASTA_RELATORIOS), ignorar_alertas=True)
    except Exception as e:  # noqa: BLE001
        logc(f"Não foi possível abrir o Chrome. Detalhe: {(str(e).strip().splitlines() or [''])[0][:200]}", "erro")
        CAT.logado = True
        raise
    driver.set_script_timeout(180)
    try:
        driver.maximize_window()
    except Exception:  # noqa: BLE001
        pass
    linhas = []
    try:
        driver.get(base)
        logc(">>> FAÇA O LOGIN na janela do Chrome. O programa continua sozinho quando a lista de despesas aparecer.", "aviso")
        try:
            aguardar_lista_despesas(driver, cfg["tempo_login"])
        except Exception:  # noqa: BLE001
            logc("Tempo de login esgotado (a lista de despesas não apareceu).", "erro")
            CAT.logado = True
            raise
        if CAT.stop.is_set():
            return linhas
        logc("Login detectado.", "ok")

        # 1) Categorias do SISGI (nomes -> ids) e conferência da planilha
        a = driver.execute_script(JS_ARVORE)
        if not a.get("cats") or a.get("subs") is None:
            raise RuntimeError("Não consegui ler as categorias na tela do SISGI.")
        arvore, nomes_cat, nomes_sub = {}, {}, {}
        for cid, cnome in a["cats"].items():
            subs = {s["nome"]: int(s["id"]) for s in (a["subs"].get(cid) or [])}
            arvore[cnome] = {"id": int(cid), "subs": subs}
            nomes_cat[cid] = cnome
            nomes_sub.update({str(i): s for s, i in subs.items()})
        mapa, avisos = dic.validar(arvore)
        logc(f"SISGI: {len(arvore)} categorias, {len(nomes_sub)} subcategorias. "
             f"Planilha: {len(mapa)} de {len(dic.regras)} palavras-chave conferem com o SISGI.")
        for av in avisos[:15]:
            logc("⚠ " + av, "aviso")
        if len(avisos) > 15:
            logc(f"… e mais {len(avisos) - 15} aviso(s) da planilha.", "aviso")
        if not mapa:
            raise RuntimeError("Nenhuma palavra-chave da planilha confere com as categorias do SISGI.")

        # 2) Lê os itens do filtro escolhido (todas as páginas)
        params = {"por_pagina": 100}
        if cfg["filtro"] != "todas":  # "todas" = sem filtro de categoria no SISGI
            params["categoria"] = cfg["filtro"]
        if cfg["busca"]:
            params["busca"] = cfg["busca"]
        if cfg["mes"]:
            params["mes"] = cfg["mes"]
        if cfg["lotacao"]:
            params["lotacao"] = cfg["lotacao"]
        itens, pagina, total = [], 1, None
        logc(f"Lendo os itens: {FILTROS_CAT[cfg['filtro']]}"
             + (f", descrição contém “{cfg['busca']}”" if cfg["busca"] else "")
             + (f", mês {cfg['mes']}" if cfg["mes"] else "") + (f", escola {cfg['lotacao']}" if cfg["lotacao"] else "") + "…")
        while not CAT.stop.is_set():
            CAT.atual = f"lendo página {pagina}"
            r = driver.execute_async_script(JS_LER_PAGINA, f"{base}?{urlencode({**params, 'pagina': pagina})}")
            if r.get("erro"):
                raise RuntimeError(r["erro"])
            if total is None:
                total = r.get("total") or 0
                CAT.total = min(total, cfg["limite"]) if cfg["limite"] else total
                logc(f"{total} item(ns) encontrados no SISGI" + (f" (limite: {cfg['limite']})" if cfg["limite"] else "") + ".")
            if total and not r["itens"] and not itens:
                raise RuntimeError(f"O SISGI mostrou {total} item(ns), mas não consegui ler as linhas da tabela "
                                   "(a tela de despesas pode ter mudado). Nada foi alterado.")
            novos = [i for i in r["itens"] if i["id"] not in {x["id"] for x in itens[-200:]}]
            itens.extend(novos)
            if pagina % 10 == 0:
                logc(f"   {len(itens)} lido(s)…")
            if not r["itens"] or len(itens) >= total or (cfg["limite"] and len(itens) >= cfg["limite"]):
                break
            pagina += 1
        if cfg["limite"]:
            itens = itens[:cfg["limite"]]
        CAT.total = len(itens)
        if CAT.stop.is_set() or not itens:
            if not itens:
                logc("Nenhum item para categorizar com esse filtro.", "aviso")
            return linhas

        # 3) Decide a categoria de cada item
        gravar = []  # (item, alvo, índice da linha no relatório)
        acoes = {}   # índice -> o que a gravação faz (categorizado / corrigido / confirmado)
        for it in itens:
            regra = dic.classificar(it["descricao"])
            alvo = mapa.get(regra.linha) if regra else None
            cat_atual, sub_atual = it["cat"], it["sub"]
            base_linha = [int(it["id"]), it["escola"], it["nota"], it["emissao"], it["descricao"], it["valor"],
                          nomes_cat.get(cat_atual, ""), nomes_sub.get(sub_atual, ""),
                          "Sugerida" if it["sugerida"] else ("Conferida" if cat_atual else "Sem categoria"),
                          regra.texto if regra else "", regra.linha if regra else None,
                          alvo[2] if alvo else "", alvo[3] if alvo else ""]
            igual = bool(alvo) and str(alvo[0]) == cat_atual and str(alvo[1]) == sub_atual
            acao = None
            if not alvo:
                res = "Sem regra na planilha" if not regra else "Sem regra válida (palavra-chave com categoria inválida)"
                CAT.existentes += 1
            elif cfg["filtro"] == "todas":
                # a planilha prevalece: corrige o que estiver diferente e confirma sugestões iguais
                if igual and not it["sugerida"]:
                    res = "Já estava correto"
                    CAT.corretos += 1
                else:
                    acao = ("confirmado" if igual else "corrigido" if cat_atual else "categorizado")
            elif cfg["filtro"] != "sem" and str(alvo[0]) != cat_atual:
                res = "Divergente: a planilha indica outra categoria (não alterado)"
                CAT.invalidas += 1
            elif cfg["filtro"] == "sugerida" and not igual:
                # mesma categoria, subcategoria diferente (ou vazia): a planilha corrige a subcategoria
                acao = "corrigido (subcategoria)"
            else:
                acao = "confirmado" if cfg["filtro"] == "sugerida" else "categorizado"
            if acao:
                acoes[len(linhas)] = acao
                gravar.append((it, alvo, len(linhas)))
                res = f"Simulação: seria {acao}" if cfg["simular"] else "Pendente"
            linhas.append(base_linha + [res])
        cont = Counter(acoes.values())
        logc(f"A gravar: {len(gravar)} (" + ", ".join(f"{n} {k}(s)" for k, n in cont.items()) + f") | "
             f"sem regra: {CAT.existentes} | divergentes: {CAT.invalidas}"
             + (f" | já corretos: {CAT.corretos}" if cfg["filtro"] == "todas" else ""))

        if cfg["simular"]:
            CAT.baixadas = len(gravar)
            CAT.processadas = len(itens)
            logc(f"SIMULAÇÃO: {len(gravar)} item(ns) seriam gravados. Nada foi gravado.", "ok")
            return linhas

        # 4) Grava em lotes (mesma ação do SISGI: confere token, escopo e registra pelo usuário logado)
        CAT.processadas = len(itens) - len(gravar)
        lote_n = 50
        for i in range(0, len(gravar), lote_n):
            if CAT.stop.is_set():
                for _, _, idx in gravar[i:]:
                    linhas[idx][-1] = "Não gravado (execução interrompida)"
                break
            lote = gravar[i:i + lote_n]
            CAT.atual = f"gravando {i + 1}–{i + len(lote)} de {len(gravar)}"
            corpo = [{"id": int(it["id"]), "token": it["token"], "descricao": it["descricao"],
                      "categoria": alvo[0], "subcategoria": alvo[1]} for it, alvo, _ in lote]
            r = driver.execute_async_script(JS_GRAVAR_LOTE, base, corpo)
            if r.get("erro") or r.get("status", 200) >= 400 or "salvos" not in r:
                msg = r.get("erro") or f"HTTP {r.get('status')}"
                for _, _, idx in gravar[i:]:
                    linhas[idx][-1] = f"Erro: {msg}"
                for it, _, _ in lote:
                    if len(CAT.falhas) < 300:
                        CAT.falhas.append({"linha": it["id"], "chave": it["descricao"], "erro": msg})
                logc(f"ERRO ao gravar: {msg}. Execução interrompida.", "erro")
                break
            com_erro = {str(x) for x in (r.get("ids_com_erro") or [])}
            for it, _, idx in lote:
                if it["id"] in com_erro:
                    linhas[idx][-1] = "Erro: recusado pelo SISGI"
                    if len(CAT.falhas) < 300:
                        CAT.falhas.append({"linha": it["id"], "chave": it["descricao"], "erro": "recusado pelo SISGI"})
                else:
                    linhas[idx][-1] = f"Gravado: {acoes.get(idx, 'categorizado')}"
            for e in (r.get("erros") or [])[:5]:
                logc("SISGI: " + str(e), "aviso")
            CAT.baixadas += int(r.get("salvos") or 0)
            CAT.processadas += len(lote)
            logc(f"   {CAT.baixadas} gravado(s) de {len(gravar)}…", "ok")
        return linhas
    finally:
        try:
            driver.quit()
        except Exception:  # noqa: BLE001
            pass


def trabalho_categorizacao(cfg):
    CAT.t0 = time.time()
    linhas = []
    try:
        dic = carregar_dicionario(cfg["planilha"])
        logc(f"Planilha: {cfg['planilha']} ({len(dic.regras)} palavras-chave ativas)")
        for av in dic.avisos[:10]:
            logc("⚠ " + av, "aviso")
        if cfg["simular"]:
            logc("MODO SIMULAÇÃO: o programa lê o SISGI e gera o relatório, mas NÃO grava nada.", "aviso")
        linhas = executar_categorizacao(cfg, dic)
        CAT.status = "parado" if CAT.stop.is_set() else "concluido"
        if not cfg["simular"] and linhas:
            logc(f"Finalizado. {CAT.baixadas} item(ns) categorizado(s) no SISGI"
                 + (f", {len(CAT.falhas)} com erro." if CAT.falhas else "."), "ok" if not CAT.falhas else "aviso")
    except Exception as e:  # noqa: BLE001
        CAT.status = "erro"
        if not CAT.logado:
            logc(f"Erro: {type(e).__name__}: {(str(e).strip().splitlines() or [''])[0][:200]}", "erro")
    finally:
        if linhas:
            try:
                CAT.relatorio = salvar_relatorio_cat(linhas, cfg)
                logc(f"Relatório salvo: {CAT.relatorio}", "ok")
            except Exception as e:  # noqa: BLE001
                logc(f"Não consegui salvar o relatório: {e}", "erro")
        CAT.t1 = time.time()
        CAT.atual = ""


# --------------------------------------------------------------------------- #
# Rotas
# --------------------------------------------------------------------------- #
@categorizacao.post("/testar")
def api_cat_testar():
    """Confere a planilha e, se vier uma descrição, diz qual categoria ela receberia."""
    d = request.get_json(silent=True) or {}
    try:
        dic = carregar_dicionario(PLANILHA_REGRAS)
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=str(e)), 400
    out = {"regras": len(dic.regras), "avisos": dic.avisos[:30], "n_avisos": len(dic.avisos)}
    desc = (d.get("descricao") or "").strip()
    if desc:
        r = dic.classificar(desc)
        out["resultado"] = ({"palavra": r.texto, "linha": r.linha, "categoria": r.categoria,
                             "subcategoria": r.subcategoria} if r else None)
    return jsonify(out)


@categorizacao.get("/categorias")
def api_cat_categorias():
    """Categorias e subcategorias da aba CATEGORIAS, para as listas do formulário."""
    try:
        return jsonify(arvore=listar_categorias(PLANILHA_REGRAS))
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=str(e)), 400


@categorizacao.post("/regra")
def api_cat_regra():
    """Acrescenta uma palavra-chave na planilha (formulário 'Nova palavra-chave')."""
    d = request.get_json(silent=True) or {}
    try:
        r = adicionar_regra(PLANILHA_REGRAS, d.get("palavra"), d.get("categoria"), d.get("subcategoria"),
                            d.get("observacao") or "")
    except PlanilhaAberta as e:
        return jsonify(erro=str(e), aberta=True), 409
    except ValueError as e:
        return jsonify(erro=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=f"Não consegui gravar na planilha: {e}"), 500
    return jsonify(r)


def abrir_no_computador(alvo):
    if sys.platform.startswith("win"):
        os.startfile(alvo)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", alvo])


@categorizacao.post("/abrir")
def api_cat_abrir():
    """Abre a planilha de palavras-chave ou o último relatório no Excel, ou a pasta dos relatórios."""
    qual = (request.get_json(silent=True) or {}).get("qual")
    if qual == "pasta":
        PASTA_RELATORIOS.mkdir(exist_ok=True)
        alvo = str(PASTA_RELATORIOS)
    else:
        alvo = CAT.relatorio if qual == "relatorio" else PLANILHA_REGRAS
    if not alvo or not os.path.exists(alvo):
        return jsonify(erro="Arquivo não encontrado."), 400
    if alvo == PLANILHA_REGRAS:
        try:  # refaz as listas suspensas (categoria/subcategoria) antes de abrir; se já estiver aberta, só abre
            atualizar_listas(alvo)
        except Exception:  # noqa: BLE001
            pass
    try:
        abrir_no_computador(alvo)
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=str(e)), 500
    return jsonify(ok=True)


@categorizacao.post("/iniciar")
def api_cat_iniciar():
    if ocupado():
        return jsonify(erro="Já existe uma execução em andamento (importação ou categorização)."), 409
    d = request.get_json(silent=True) or {}
    try:
        dic = carregar_dicionario(PLANILHA_REGRAS)
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=str(e)), 400
    if not dic.regras:
        return jsonify(erro="A planilha não tem nenhuma palavra-chave ativa."), 400
    url = (d.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return jsonify(erro="Informe o endereço do SISGI começando com http:// ou https://"), 400
    filtro = d.get("filtro") or "sem"
    if filtro not in FILTROS_CAT:
        return jsonify(erro="Escolha quais itens categorizar."), 400
    mes = (d.get("mes") or "").strip() or None
    if mes and not (len(mes) == 7 and mes[4] == "-" and mes[:4].isdigit() and mes[5:].isdigit()):
        return jsonify(erro="Mês inválido (use AAAA-MM)."), 400
    try:
        lotacao = int(d.get("lotacao")) if str(d.get("lotacao") or "").strip() else None
        limite = int(d.get("limite")) if str(d.get("limite") or "").strip() else None
    except ValueError:
        return jsonify(erro="Código da escola ou limite inválido (use só números)."), 400
    if limite is not None and limite < 1:
        return jsonify(erro="O limite deve ser 1 ou mais."), 400
    busca = " ".join(str(d.get("busca") or "").split())[:100] or None
    cfg = {"planilha": PLANILHA_REGRAS, "url": url, "filtro": filtro, "busca": busca, "mes": mes,
           "lotacao": lotacao, "limite": limite, "simular": bool(d.get("simular")), "tempo_login": 300}
    CAT.reset()
    CAT.relatorio = ""
    CAT.corretos = 0
    CAT.status = "rodando"
    CAT.pasta = str(PASTA_RELATORIOS)
    CAT.simulado = cfg["simular"]
    threading.Thread(target=trabalho_categorizacao, args=(cfg,), daemon=True).start()
    return jsonify(ok=True)


@categorizacao.post("/parar")
def api_cat_parar():
    if CAT.status == "rodando":
        CAT.status = "parando"
        CAT.stop.set()
        logc("Parando… vou terminar o lote atual e fechar o navegador.", "aviso")
    return jsonify(ok=True)


@categorizacao.get("/status")
def api_cat_status():
    desde = int(request.args.get("desde", 0))
    t0 = CAT.t0
    fim = CAT.t1 or time.time()
    with CAT.lock:
        logs = CAT.logs[desde:]
        n = len(CAT.logs)
    return jsonify(
        status=CAT.status, total=CAT.total, processadas=CAT.processadas,
        baixadas=CAT.baixadas, existentes=CAT.existentes, invalidas=CAT.invalidas,
        falhas=CAT.falhas, atual=CAT.atual, simulado=CAT.simulado, corretos=CAT.corretos,
        relatorio=CAT.relatorio, decorrido=int(fim - t0) if t0 else 0, logs=logs, n=n)
