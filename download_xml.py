"""
Download dos XMLs de NF-e pela chave de acesso (página "Baixar XML").

Migrado do projeto baixador-xml-local (aba "1 - Baixar XMLs").
A pessoa envia a planilha com as chaves de acesso, escolhe as linhas e a pasta,
e o programa abre uma janela real do Google Chrome (Selenium) no site
consultadanfe.com e repete o que seria feito à mão: cola a chave, clica em
"Imprimir DANFE" e depois em "Baixar XML". Cada XML é salvo como <chave>.xml.

As rotas ficam no Blueprint "download", ligado no app.py.
"""
import csv
import glob
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request

from importacao_sisgi import TRABALHOS, Job, criar_driver, ocupado

download = Blueprint("download", __name__, url_prefix="/api/baixar")

SITE_URL = os.environ.get("NFE_SITE_URL", "https://consultadanfe.com/")
XP_BUSCAR = "//button[normalize-space(.)='Imprimir DANFE']"
XP_BAIXAR_XML = "//button[normalize-space(.)='Baixar XML']"
UPLOAD_DIR = Path(tempfile.gettempdir()) / "baixador_nfe_uploads"

JOB = Job()
TRABALHOS.append(JOB)


class Planilha:
    """A última planilha enviada: nome, colunas e linhas (sem o cabeçalho)."""
    nome = ""
    colunas = []
    linhas = []


PLANILHA = Planilha()


def log(msg, nivel="info"):
    with JOB.lock:
        if len(JOB.logs) < 50000:
            JOB.logs.append({"t": time.strftime("%H:%M:%S"), "n": nivel, "m": msg})


def texto(v):
    """Valor de uma célula como texto (número inteiro sem o '.0')."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def so_digitos(v):
    return "".join(ch for ch in texto(v) if ch.isdigit())


# --------------------------------------------------------------------------- #
# Planilha
# --------------------------------------------------------------------------- #
def ler_planilha(caminho: Path):
    """Devolve (colunas, linhas). A 1ª linha do arquivo é o cabeçalho."""
    if caminho.suffix.lower() == ".csv":
        for enc in ("utf-8-sig", "latin-1"):
            try:
                with open(caminho, encoding=enc, newline="") as f:
                    amostra = f.read(64 * 1024)
                    f.seek(0)
                    try:
                        dialeto = csv.Sniffer().sniff(amostra, delimiters=";,\t|")
                    except csv.Error:
                        dialeto = csv.excel
                    tabela = list(csv.reader(f, dialeto))
                break
            except UnicodeDecodeError:
                continue
    else:
        import openpyxl
        wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
        try:
            tabela = [tuple(l) for l in wb.worksheets[0].iter_rows(values_only=True)]
        finally:
            wb.close()

    while tabela and not any(texto(v).strip() for v in tabela[-1]):
        tabela.pop()  # linhas vazias no fim
    if not tabela:
        return [], []
    colunas, vistos = [], {}
    for i, c in enumerate(tabela[0]):
        nome = texto(c).strip() or f"Coluna {i + 1}"
        if nome in vistos:  # nomes repetidos ganham .1, .2… (como no pandas)
            vistos[nome] += 1
            nome = f"{nome}.{vistos[nome]}"
        else:
            vistos[nome] = 0
        colunas.append(nome)
    return colunas, tabela[1:]


def valores(coluna):
    i = PLANILHA.colunas.index(coluna)
    return [l[i] if i < len(l) else None for l in PLANILHA.linhas]


def detectar_coluna():
    cols = PLANILHA.colunas
    if "CHAVE_ACESSO_NOTA" in cols:
        return "CHAVE_ACESSO_NOTA"
    melhor, melhor_pct = None, 0.0
    for c in cols:
        amostra = [v for v in valores(c) if texto(v).strip()][:200]
        if not amostra:
            continue
        pct = sum(len(so_digitos(v)) == 44 for v in amostra) / len(amostra)
        if pct > melhor_pct:
            melhor, melhor_pct = c, pct
    if melhor and melhor_pct >= 0.5:
        return melhor
    for c in cols:
        if "chave" in c.lower():
            return c
    return cols[0]


def info_coluna(nome):
    serie = valores(nome)
    return {"total": len(serie), "validas": sum(len(so_digitos(v)) == 44 for v in serie)}


@download.post("/planilha")
def api_planilha():
    arq = request.files.get("arquivo")
    if not arq or not arq.filename:
        return jsonify(erro="Nenhum arquivo enviado."), 400
    ext = Path(arq.filename).suffix.lower()
    if ext not in (".xlsx", ".xlsm", ".csv"):
        return jsonify(erro="Formato não suportado. Use .xlsx, .xlsm ou .csv."), 400
    UPLOAD_DIR.mkdir(exist_ok=True)
    tmp = UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    arq.save(tmp)
    try:
        colunas, linhas = ler_planilha(tmp)
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=f"Não consegui ler a planilha: {e}"), 400
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    if not colunas or not linhas:
        return jsonify(erro="A planilha está vazia."), 400
    PLANILHA.nome, PLANILHA.colunas, PLANILHA.linhas = arq.filename, colunas, linhas
    sugerida = detectar_coluna()
    return jsonify(nome=arq.filename, colunas=colunas, sugerida=sugerida, **info_coluna(sugerida))


@download.get("/coluna")
def api_coluna():
    nome = request.args.get("nome", "")
    if nome not in PLANILHA.colunas:
        return jsonify(erro="Coluna não encontrada. Envie a planilha de novo."), 400
    return jsonify(info_coluna(nome))


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #
def dormir(seg):
    """Dorme em fatias curtas para responder rápido ao botão Parar."""
    fim = time.time() + seg
    while time.time() < fim and not JOB.stop.is_set():
        time.sleep(0.3)


def executar(cfg, itens):
    """itens = [(numero_da_linha, valor_bruto)]"""
    from selenium.common.exceptions import (ElementClickInterceptedException,
                                            ElementNotInteractableException)
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    pasta = cfg["pasta"]
    pausa = (cfg["pausa_min"], cfg["pausa_max"])
    pausa_longa = (cfg["pausa_longa_min"], cfg["pausa_longa_max"])
    lote = cfg["lote_pausa_longa"]
    tmax = cfg["tempo_max_download"]

    def xmls():
        return set(glob.glob(os.path.join(pasta, "*.xml")))

    def aguardar_download(antes):
        fim = time.time() + tmax
        while time.time() < fim:
            novos = xmls() - antes
            if novos and not glob.glob(os.path.join(pasta, "*.crdownload")):
                return novos.pop()
            time.sleep(0.5)
        return None

    def fechar_popup(driver):
        try:
            for b in driver.find_elements(By.CSS_SELECTOR, "button.swal-button--cancel"):
                if b.is_displayed():
                    driver.execute_script("arguments[0].click();", b)
                    time.sleep(0.8)
        except Exception:  # noqa: BLE001
            pass

    def clicar(driver, el):
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        time.sleep(random.uniform(0.8, 1.5))
        try:
            el.click()
        except (ElementClickInterceptedException, ElementNotInteractableException):
            driver.execute_script("arguments[0].click();", el)

    log("Abrindo o Google Chrome… (não feche a janela que vai aparecer)")
    try:
        driver = criar_driver(pasta)
    except Exception as e:  # noqa: BLE001
        det = (str(e).strip().splitlines() or [""])[0][:200]
        log("Não foi possível abrir o Chrome. Verifique se o Google Chrome está instalado "
            "e atualizado e se há internet (o driver é baixado na 1ª vez). "
            f"Detalhe: {det}", "erro")
        JOB.logado = True
        raise

    falhas_seguidas = 0
    try:
        for num, bruto in itens:
            if JOB.stop.is_set():
                break
            chave = so_digitos(bruto)
            JOB.atual = chave
            if len(chave) != 44:
                JOB.invalidas += 1
                JOB.processadas += 1
                log(f"[{num}] Pulando: chave inválida ({chave or 'vazia'}).", "aviso")
                continue
            destino = os.path.join(pasta, f"{chave}.xml")
            if os.path.exists(destino):
                JOB.existentes += 1
                JOB.processadas += 1
                log(f"[{num}] Já baixada, pulando: {chave}")
                continue

            log(f"[{num}] Processando chave: {chave}")
            try:
                driver.get(SITE_URL)
                wait = WebDriverWait(driver, 30)
                fechar_popup(driver)
                campo = wait.until(EC.element_to_be_clickable((By.ID, "accessKey")))
                campo.clear()
                campo.send_keys(chave)
                clicar(driver, wait.until(EC.element_to_be_clickable((By.XPATH, XP_BUSCAR))))
                botao_xml = wait.until(EC.visibility_of_element_located((By.XPATH, XP_BAIXAR_XML)))
                antes = xmls()
                clicar(driver, botao_xml)
                novo = aguardar_download(antes)
                if novo is None:
                    raise TimeoutError("o arquivo XML não apareceu na pasta")
                os.replace(novo, destino)
                JOB.baixadas += 1
                falhas_seguidas = 0
                log(f"   OK: {chave}.xml", "ok")
            except Exception as e:  # noqa: BLE001
                msg = (str(e).strip().splitlines() or [""])[0][:160]
                JOB.falhas.append({"linha": num, "chave": chave, "erro": f"{type(e).__name__}: {msg}"})
                log(f"   ERRO na chave {chave}: {type(e).__name__}: {msg}", "erro")
                falhas_seguidas += 1
                try:  # a janela foi fechada?
                    if not driver.window_handles:
                        raise RuntimeError
                except Exception:  # noqa: BLE001
                    log("A janela do Chrome foi fechada. Execução interrompida.", "erro")
                    JOB.processadas += 1
                    break
                if falhas_seguidas >= 5 and falhas_seguidas % 5 == 0:
                    log(f"{falhas_seguidas} falhas seguidas — o site pode estar bloqueando "
                        "ou exigindo a verificação anti-robô na janela do Chrome.", "aviso")
            JOB.processadas += 1

            if JOB.stop.is_set():
                break
            if JOB.baixadas and lote and JOB.baixadas % lote == 0 and JOB.processadas < JOB.total:
                p = random.uniform(*pausa_longa)
                log(f"   (pausa longa de {p:.0f}s)")
                dormir(p)
            else:
                dormir(random.uniform(*pausa))
    finally:
        try:
            driver.quit()
        except Exception:  # noqa: BLE001
            pass


def simular(itens, pasta):
    novas = 0
    for num, bruto in itens:
        if JOB.stop.is_set():
            break
        chave = so_digitos(bruto)
        JOB.processadas += 1
        if len(chave) != 44:
            JOB.invalidas += 1
            log(f"[{num}] Chave inválida ({chave or 'vazia'}).", "aviso")
        elif os.path.exists(os.path.join(pasta, f"{chave}.xml")):
            JOB.existentes += 1
            if JOB.existentes <= 20:
                log(f"[{num}] Já baixada: {chave}")
        else:
            novas += 1
            if novas <= 20:
                log(f"[{num}] Seria baixada: {chave}")
    if novas > 20:
        log(f"… e mais {novas - 20} chave(s) a baixar.")
    log(f"Simulação: {novas} a baixar, {JOB.existentes} já existem, {JOB.invalidas} inválida(s).", "ok")
    JOB.baixadas = 0


def trabalho(cfg, itens):
    JOB.t0 = time.time()
    try:
        if cfg["simular"]:
            log("MODO SIMULAÇÃO: nada será baixado e o Chrome não será aberto.", "aviso")
            simular(itens, cfg["pasta"])
        else:
            executar(cfg, itens)
        JOB.status = "parado" if JOB.stop.is_set() else "concluido"
        if not cfg["simular"]:
            log(f"Processo finalizado! {JOB.baixadas} XML(s) baixado(s), "
                f"{len(JOB.falhas)} falha(s). Pasta: {cfg['pasta']}",
                "ok" if not JOB.falhas else "aviso")
            if JOB.falhas:
                log("Dica: é só executar de novo com o mesmo intervalo — as chaves já "
                    "baixadas são puladas e só as que falharam são tentadas outra vez.")
    except Exception as e:  # noqa: BLE001
        JOB.status = "erro"
        if not JOB.logado:
            log(f"Erro inesperado: {type(e).__name__}: {(str(e).strip().splitlines() or [''])[0][:200]}", "erro")
    finally:
        JOB.t1 = time.time()
        JOB.atual = ""


def _num(d, chave, padrao, minimo=0.0):
    try:
        v = float(d.get(chave, padrao))
    except (TypeError, ValueError):
        v = padrao
    return max(v, minimo)


# --------------------------------------------------------------------------- #
# Rotas da execução
# --------------------------------------------------------------------------- #
@download.post("/iniciar")
def api_iniciar():
    if ocupado():
        return jsonify(erro="Já existe uma execução em andamento."), 409
    d = request.get_json()
    if not PLANILHA.linhas:
        return jsonify(erro="Escolha a planilha primeiro."), 400
    coluna = d.get("coluna")
    if coluna not in PLANILHA.colunas:
        return jsonify(erro="Escolha a coluna das chaves de acesso."), 400
    total_linhas = len(PLANILHA.linhas)
    try:
        inicio = int(d.get("inicio") or 1)
        fim_raw = d.get("fim")
        fim = int(fim_raw) if fim_raw not in (None, "") else total_linhas
    except ValueError:
        return jsonify(erro="Linha inicial/final inválida."), 400
    if inicio < 1 or inicio > total_linhas:
        return jsonify(erro=f"A linha inicial deve estar entre 1 e {total_linhas}."), 400
    if fim < inicio:
        return jsonify(erro="A linha final deve ser maior ou igual à inicial."), 400
    fim = min(fim, total_linhas)
    pasta = (d.get("pasta") or "").strip()
    if not pasta:
        return jsonify(erro="Escolha a pasta onde salvar os XMLs."), 400
    pasta = os.path.abspath(os.path.expanduser(pasta))
    try:
        os.makedirs(pasta, exist_ok=True)
        teste = os.path.join(pasta, ".teste_escrita")
        with open(teste, "w") as f:
            f.write("ok")
        os.remove(teste)
    except OSError as e:
        return jsonify(erro=f"Sem permissão para gravar nessa pasta: {e}"), 400

    o = d.get("opcoes") or {}
    cfg = {
        "pasta": pasta,
        "simular": bool(d.get("simular")),
        "pausa_min": _num(o, "pausa_min", 5),
        "pausa_max": _num(o, "pausa_max", 9),
        "lote_pausa_longa": int(_num(o, "lote_pausa_longa", 10)),
        "pausa_longa_min": _num(o, "pausa_longa_min", 30),
        "pausa_longa_max": _num(o, "pausa_longa_max", 60),
        "tempo_max_download": _num(o, "tempo_max_download", 40, 5),
    }
    cfg["pausa_max"] = max(cfg["pausa_max"], cfg["pausa_min"])
    cfg["pausa_longa_max"] = max(cfg["pausa_longa_max"], cfg["pausa_longa_min"])

    serie = valores(coluna)
    itens = [(i + 1, serie[i]) for i in range(inicio - 1, fim)]

    JOB.reset()
    JOB.status = "rodando"
    JOB.total = len(itens)
    JOB.pasta = pasta
    JOB.simulado = cfg["simular"]
    log(f"Planilha: {PLANILHA.nome} | coluna: {coluna} | total: {total_linhas} linhas")
    log(f"Processando linhas {inicio} a {fim} ({len(itens)} chaves) → {pasta}")
    if not cfg["simular"]:
        media = (cfg["pausa_min"] + cfg["pausa_max"]) / 2 + 8
        extra = (len(itens) // max(cfg["lote_pausa_longa"], 1)) * \
            (cfg["pausa_longa_min"] + cfg["pausa_longa_max"]) / 2 if cfg["lote_pausa_longa"] else 0
        log(f"Tempo estimado: cerca de {int((len(itens) * media + extra) / 60) + 1} min.")
    threading.Thread(target=trabalho, args=(cfg, itens), daemon=True).start()
    return jsonify(ok=True)


@download.post("/parar")
def api_parar():
    if JOB.status == "rodando":
        JOB.status = "parando"
        JOB.stop.set()
        log("Parando… vou terminar a nota atual e fechar o navegador.", "aviso")
    return jsonify(ok=True)


@download.get("/status")
def api_status():
    desde = int(request.args.get("desde", 0))
    t0 = JOB.t0
    fim = JOB.t1 or time.time()
    with JOB.lock:
        logs = JOB.logs[desde:]
        n = len(JOB.logs)
    return jsonify(
        status=JOB.status, total=JOB.total, processadas=JOB.processadas,
        baixadas=JOB.baixadas, existentes=JOB.existentes, invalidas=JOB.invalidas,
        falhas=JOB.falhas, atual=JOB.atual, pasta=JOB.pasta, simulado=JOB.simulado,
        decorrido=int(fim - t0) if t0 else 0, logs=logs, n=n)


@download.post("/abrir-pasta")
def api_abrir_pasta():
    pasta = JOB.pasta
    if not pasta or not os.path.isdir(pasta):
        return jsonify(erro="Pasta não encontrada."), 400
    try:
        if sys.platform.startswith("win"):
            os.startfile(pasta)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", pasta])
        else:
            subprocess.Popen(["xdg-open", pasta])
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=str(e)), 500
    return jsonify(ok=True)
