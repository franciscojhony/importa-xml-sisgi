"""
Importação de XMLs de NF-e no SISGI (página "Importar XML").

Migrado do projeto baixador-xml-local (aba "2 - Importar no SISGI").
Abre uma janela real do Google Chrome (Selenium), a pessoa faz o login e o
programa envia os XMLs em lotes, agrupados pelo mês de emissão.

As rotas ficam em um Blueprint: um "pedaço" de aplicação Flask em outro
arquivo, que o app.py liga com app.register_blueprint(importacao).
"""
import glob
import os
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from flask import Blueprint, jsonify, request

importacao = Blueprint("importacao", __name__, url_prefix="/api")

URL_SISGI_PADRAO = os.environ.get("NFE_SISGI_URL", "")  # vazio: a pessoa informa na tela
ARQUIVO_LOG_SISGI = "sisgi_importados.txt"  # guardado dentro da pasta dos XMLs


# --------------------------------------------------------------------------- #
# Estado da importação (uma por vez)
# --------------------------------------------------------------------------- #
class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.status = "ocioso"  # ocioso | rodando | parando | concluido | parado | erro
        self.logs = []
        self.total = 0
        self.processadas = 0
        self.baixadas = 0
        self.existentes = 0
        self.invalidas = 0
        self.falhas = []
        self.atual = ""
        self.pasta = ""
        self.simulado = False
        self.t0 = None
        self.t1 = None
        self.stop = threading.Event()
        self.logado = False
        self.fim_ok = False


IMP = Job()
TRABALHOS = [IMP]  # outros módulos (download, categorização) acrescentam o seu Job aqui


def ocupado():
    """Só uma automação do Chrome por vez (download, importação ou categorização)."""
    return any(j.status in ("rodando", "parando") for j in TRABALHOS)


def logi(msg, nivel="info"):
    with IMP.lock:
        if len(IMP.logs) < 50000:
            IMP.logs.append({"t": time.strftime("%H:%M:%S"), "n": nivel, "m": msg})


# --------------------------------------------------------------------------- #
# Seletor de pastas (o navegador não revela caminhos, então listamos no servidor)
# --------------------------------------------------------------------------- #
def atalhos():
    home = Path.home()
    out = [("Início", str(home))]
    for n in ("Documents", "Documentos", "Downloads", "Desktop", "Área de Trabalho"):
        p = home / n
        if p.is_dir():
            out.append((n, str(p)))
    if os.name == "nt":
        import string
        for letra in string.ascii_uppercase:
            d = f"{letra}:\\"
            if os.path.exists(d):
                out.append((d, d))
    else:
        out.append(("/", "/"))
    return [{"nome": n, "caminho": c} for n, c in out]


@importacao.get("/pastas")
def api_pastas():
    p = request.args.get("path") or str(Path.home())
    path = Path(p).expanduser()
    while not path.is_dir() and path != path.parent:
        path = path.parent
    try:
        dirs = sorted(
            (d.name for d in path.iterdir()
             if d.is_dir() and not d.name.startswith(".")),
            key=str.lower)
    except (PermissionError, OSError):
        dirs = []
    pai = str(path.parent) if path.parent != path else None
    return jsonify(path=str(path), pai=pai, pastas=dirs, atalhos=atalhos())


@importacao.post("/pastas/nova")
def api_pasta_nova():
    d = request.get_json()
    nome = (d.get("nome") or "").strip()
    if not nome or any(c in nome for c in '\\/:*?"<>|'):
        return jsonify(erro="Nome de pasta inválido."), 400
    novo = Path(d.get("path", "")) / nome
    try:
        novo.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return jsonify(erro=f"Não foi possível criar a pasta: {e}"), 400
    return jsonify(path=str(novo))


_JANELA_PASTA = threading.Lock()  # uma janela "Selecionar pasta" por vez


def trazer_para_frente(raiz):
    """Dá o foco do teclado à janelinha do Tk (e, com ela, à janela de pasta que vai abrir).
    O Windows não deixa um programa em segundo plano tomar o foco; o jeito aceito é ligar-se
    por um instante à janela que está na frente (o navegador) e pedir o foco de lá.
    Sem isso a janela aparece, mas o teclado (Esc, Enter) continua no navegador."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        janela = int(raiz.wm_frame(), 16)
        da_frente = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
        esta = kernel32.GetCurrentThreadId()
        ligou = da_frente and da_frente != esta and user32.AttachThreadInput(esta, da_frente, True)
        try:
            user32.BringWindowToTop(janela)
            user32.SetForegroundWindow(janela)
        finally:
            if ligou:
                user32.AttachThreadInput(esta, da_frente, False)
    except Exception:  # noqa: BLE001  (sem o foco, a janela funciona com o mouse)
        pass


@importacao.post("/pastas/escolher")
def api_pasta_escolher():
    """Abre a janela "Selecionar pasta" do Windows (funciona porque o Flask roda neste computador).
    Devolve {"path": caminho} ou {"path": ""} se a pessoa cancelar. Se a janela não puder abrir,
    responde com erro e a página usa a janela própria (rota /pastas)."""
    if not _JANELA_PASTA.acquire(blocking=False):
        return jsonify(erro="A janela de escolher pasta já está aberta (pode estar atrás do navegador)."), 409
    try:
        import tkinter
        from tkinter import filedialog

        dados = request.get_json(silent=True) or {}
        inicial = (dados.get("inicial") or "").strip()
        inicial = os.path.expanduser(inicial) if inicial else str(Path.home())
        while inicial and not os.path.isdir(inicial) and os.path.dirname(inicial) != inicial:
            inicial = os.path.dirname(inicial)  # a pasta ainda não existe: começa pela mais próxima

        raiz = tkinter.Tk()
        try:
            # A janela do Windows abre junto da janela "dona". Em vez de ocultar a janelinha vazia
            # do Tk (oculta, ela fica no canto do monitor principal), ela fica invisível em cima
            # do navegador, para a janela de pasta abrir no mesmo monitor.
            raiz.overrideredirect(True)          # sem barra de título
            raiz.attributes("-alpha", 0.0)       # transparente
            raiz.attributes("-topmost", True)    # tenta abrir na frente do navegador
            try:
                x, y = int(dados.get("x")), int(dados.get("y"))
                raiz.geometry(f"1x1+{x}+{y}")
            except (TypeError, ValueError):
                raiz.geometry("1x1+0+0")
            raiz.update()
            trazer_para_frente(raiz)
            raiz.focus_force()
            escolhida = filedialog.askdirectory(parent=raiz, initialdir=inicial or None,
                                                title="Escolha a pasta", mustexist=False)
        finally:
            raiz.destroy()
    except Exception as e:  # noqa: BLE001
        return jsonify(erro=f"Não foi possível abrir a janela do Windows: {e}"), 500
    finally:
        _JANELA_PASTA.release()
    return jsonify(path=os.path.normpath(escolhida) if escolhida else "")


@importacao.post("/abrir-pasta")
def api_abrir_pasta():
    pasta = IMP.pasta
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


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #
def dormir_i(seg):
    fim = time.time() + seg
    while time.time() < fim and not IMP.stop.is_set():
        time.sleep(0.3)


def criar_driver(pasta, ignorar_alertas=False):
    from selenium import webdriver

    opts = webdriver.ChromeOptions()
    opts.add_experimental_option("prefs", {
        "download.default_directory": pasta,
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "safebrowsing.enabled": True,
    })
    # Variáveis só para testes automatizados; o uso normal NÃO usa modo invisível,
    # pois o site costuma bloquear.
    if ignorar_alertas:  # não aborta se aparecer alert() no site
        opts.set_capability("unhandledPromptBehavior", "ignore")
    if os.environ.get("NFE_CHROME_BINARY"):
        opts.binary_location = os.environ["NFE_CHROME_BINARY"]
    if os.environ.get("NFE_HEADLESS") == "1":
        opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
    if os.environ.get("NFE_CHROMEDRIVER"):
        from selenium.webdriver.chrome.service import Service
        return webdriver.Chrome(service=Service(os.environ["NFE_CHROMEDRIVER"]), options=opts)
    try:
        return webdriver.Chrome(options=opts)
    except Exception as e1:  # noqa: BLE001
        try:  # Selenium antigo / sem acesso ao Selenium Manager: usa webdriver_manager
            from selenium.webdriver.chrome.service import Service
            from webdriver_manager.chrome import ChromeDriverManager
            return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
        except ImportError:
            raise e1


def mes_emissao(caminho):
    """AAAA-MM da data de emissão (dhEmi/dEmi) — o SISGI só aceita notas do mês de competência."""
    with open(caminho, "rb") as arq:  # o with fecha o arquivo mesmo saindo no meio da leitura
        for _, el in ET.iterparse(arq, events=("end",)):
            tag = el.tag.split("}")[-1]
            if tag in ("dhEmi", "dEmi") and el.text:
                return el.text.strip()[:7]
    return None


def planejar_importacao(cfg):
    """Devolve (por_mes, sem_data, ja_enviados:int) conforme as configurações."""
    pasta = cfg["pasta"]
    enviados = set()
    log_path = os.path.join(pasta, ARQUIVO_LOG_SISGI)
    if not cfg["reenviar"] and os.path.exists(log_path):
        with open(log_path, encoding="utf-8") as f:
            enviados = {l.strip() for l in f if l.strip()}
    por_mes, sem_data = defaultdict(list), []
    for arq in sorted(glob.glob(os.path.join(pasta, "*.xml"))):
        if os.path.basename(arq) in enviados:
            continue
        try:
            mes = mes_emissao(arq)
        except ET.ParseError:
            mes = None
        if not mes:
            sem_data.append(arq)
            continue
        if cfg["mes_filtro"] and mes != cfg["mes_filtro"]:
            continue
        por_mes[mes].append(arq)
    if cfg["limite"]:
        restante = cfg["limite"]
        for mes in sorted(por_mes):
            por_mes[mes] = por_mes[mes][:max(restante, 0)]
            restante -= len(por_mes[mes])
    return por_mes, sem_data, len(enviados)


def executar_importacao(cfg, por_mes):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    pasta, url, lote_n = cfg["pasta"], cfg["url"], cfg["lote"]
    log_path = os.path.join(pasta, ARQUIVO_LOG_SISGI)

    logi("Abrindo o Google Chrome… (não feche a janela que vai aparecer)")
    try:
        driver = criar_driver(pasta, ignorar_alertas=True)
    except Exception as e:  # noqa: BLE001
        det = (str(e).strip().splitlines() or [""])[0][:200]
        logi(f"Não foi possível abrir o Chrome. Detalhe: {det}", "erro")
        IMP.logado = True
        raise
    try:
        driver.maximize_window()
    except Exception:  # noqa: BLE001
        pass

    def mensagens_da_pagina():
        sel = ".alert, .toast, .swal2-popup, .swal-modal, .mensagem, .flash, [role=alert]"
        out = []
        for e in driver.find_elements(By.CSS_SELECTOR, sel):
            try:
                if e.is_displayed() and e.text.strip():
                    out.append(e.text.strip())
            except Exception:  # noqa: BLE001
                pass
        return out

    try:
        driver.get(url)
        logi(">>> FAÇA O LOGIN na janela do Chrome. O programa continua sozinho quando a lista de despesas aparecer.", "aviso")
        vistos = set()

        def login_ok(d):
            if IMP.stop.is_set():
                return True
            try:
                return bool(d.find_elements(By.ID, "btnAbrirImportarXml"))
            except Exception:  # noqa: BLE001  (ex.: alert aberto na tela)
                try:
                    txt = d.switch_to.alert.text
                    if txt not in vistos:
                        vistos.add(txt)
                        logi(f"(alerta do site: {txt!r} — clique OK na janela)", "aviso")
                except Exception:  # noqa: BLE001
                    pass
                return False

        try:
            WebDriverWait(driver, cfg["tempo_login"], poll_frequency=1).until(login_ok)
        except Exception:  # noqa: BLE001
            logi("Tempo de login esgotado (a lista de despesas não apareceu).", "erro")
            IMP.logado = True
            raise
        if IMP.stop.is_set():
            return
        logi("Login detectado. Iniciando importação…", "ok")

        def abrir_modal():
            wait = WebDriverWait(driver, 20)
            btn = wait.until(EC.element_to_be_clickable((By.ID, "btnAbrirImportarXml")))
            driver.execute_script("arguments[0].click();", btn)
            wait.until(EC.visibility_of_element_located((By.ID, "modal_arquivos_xml")))

        for mes in sorted(por_mes):
            arquivos = por_mes[mes]
            for i in range(0, len(arquivos), lote_n):
                if IMP.stop.is_set():
                    return
                lote = arquivos[i:i + lote_n]
                logi(f"[{mes}] lote {i // lote_n + 1}: {len(lote)} arquivo(s)")
                IMP.atual = f"{mes} · lote {i // lote_n + 1}"
                try:
                    driver.get(url)
                    abrir_modal()
                    comp = driver.find_element(By.ID, "modal_competencia")
                    driver.execute_script(
                        "arguments[0].value = arguments[1];"
                        "arguments[0].dispatchEvent(new Event('input',{bubbles:true}));"
                        "arguments[0].dispatchEvent(new Event('change',{bubbles:true}));", comp, mes)
                    driver.find_element(By.ID, "modal_arquivos_xml").send_keys("\n".join(lote))
                    antigo = driver.find_element(By.TAG_NAME, "html")
                    driver.execute_script("arguments[0].click();",
                                          driver.find_element(By.ID, "btnConfirmarImportarXml"))

                    # o SISGI responde com alert() e/ou recarrega a página: lê, confirma e segue
                    fim = time.time() + cfg["tempo_importar"]
                    ultimo_alerta, respondeu = None, False
                    while time.time() < fim and not IMP.stop.is_set():
                        try:
                            al = driver.switch_to.alert
                            txt = al.text
                            al.accept()
                            logi("SISGI: " + txt.replace("\n", " | "))
                            ultimo_alerta = time.time()
                            respondeu = True
                            time.sleep(1.5)
                            continue
                        except Exception:  # noqa: BLE001
                            pass
                        try:
                            antigo.is_enabled()  # lança erro se a página já recarregou
                        except Exception as ex:  # noqa: BLE001
                            if "stale" in type(ex).__name__.lower():
                                respondeu = True
                                time.sleep(1.5)
                                break
                        if ultimo_alerta and time.time() - ultimo_alerta > 5:
                            break
                        time.sleep(0.5)
                    else:
                        if not IMP.stop.is_set():
                            logi("⚠ o SISGI não respondeu no tempo esperado.", "aviso")
                    try:
                        for m in mensagens_da_pagina():
                            logi("SISGI: " + m.replace("\n", " | "))
                    except Exception:  # noqa: BLE001
                        pass
                    if respondeu:
                        with open(log_path, "a", encoding="utf-8") as f:
                            for a in lote:
                                f.write(os.path.basename(a) + "\n")
                        IMP.baixadas += len(lote)
                    else:  # sem resposta: não registra, para o lote ser tentado de novo
                        for a in lote:
                            IMP.falhas.append({"linha": mes, "chave": os.path.basename(a),
                                               "erro": "Sem confirmação do SISGI"})
                        logi(f"⚠ lote {mes}/{i // lote_n + 1} sem confirmação: não foi registrado como enviado. "
                             "Confira no SISGI antes de importar de novo.", "aviso")
                except Exception as e:  # noqa: BLE001
                    msg = (str(e).strip().splitlines() or [""])[0][:160]
                    for a in lote:
                        IMP.falhas.append({"linha": mes, "chave": os.path.basename(a),
                                           "erro": f"{type(e).__name__}: {msg}"})
                    logi(f"ERRO no lote {mes}/{i // lote_n + 1}: {type(e).__name__}: {msg}", "erro")
                IMP.processadas += len(lote)
                dormir_i(2)
    finally:
        # Avisa na tela do Chrome e só fecha quando você clicar em OK (como no notebook)
        try:
            if not IMP.stop.is_set() and IMP.baixadas:
                IMP.fim_ok = True
                driver.execute_script(
                    "setTimeout(function(){alert(arguments[0]);}, 100);",
                    f"Importação finalizada!\n\n{IMP.baixadas} arquivo(s) enviado(s) ao SISGI.\n\n"
                    "Clique em OK para fechar o navegador.")
                logi("Importação finalizada. Clique em OK na janela do Chrome para fechá-la.", "ok")
                fim = time.time() + 600
                apareceu = False
                while time.time() < fim and not IMP.stop.is_set():
                    try:
                        driver.switch_to.alert.text
                        apareceu = True
                    except Exception:  # noqa: BLE001
                        if apareceu:
                            break
                    time.sleep(0.5)
        except Exception:  # noqa: BLE001
            pass
        try:
            driver.quit()
        except Exception:  # noqa: BLE001
            pass


def trabalho_importacao(cfg):
    IMP.t0 = time.time()
    try:
        por_mes, sem_data, ja = planejar_importacao(cfg)
        total = sum(len(v) for v in por_mes.values())
        IMP.total = total
        IMP.existentes = ja
        IMP.invalidas = len(sem_data)
        logi(f"Pasta: {cfg['pasta']}")
        logi(f"XMLs a importar: {total} | já enviados antes: {ja} | ilegíveis/sem data: {len(sem_data)}")
        for mes in sorted(por_mes):
            logi(f"   {mes}: {len(por_mes[mes])} arquivo(s)")
        for a in sem_data:
            logi(f"⚠ sem data de emissão: {os.path.basename(a)}", "aviso")
        if total == 0:
            logi("Nada a enviar.", "aviso")
        elif cfg["simular"]:
            logi("MODO SIMULAÇÃO: nenhum arquivo foi enviado e o Chrome não foi aberto.", "aviso")
        else:
            executar_importacao(cfg, por_mes)
            logi(f"Finalizado. {IMP.baixadas} arquivo(s) enviado(s) ao SISGI"
                 + (f", {len(IMP.falhas)} com erro." if IMP.falhas else "."),
                 "ok" if not IMP.falhas else "aviso")
        IMP.status = "parado" if (IMP.stop.is_set() and not IMP.fim_ok) else "concluido"
    except Exception as e:  # noqa: BLE001
        IMP.status = "erro"
        if not IMP.logado:
            logi(f"Erro inesperado: {type(e).__name__}: {(str(e).strip().splitlines() or [''])[0][:200]}", "erro")
    finally:
        IMP.t1 = time.time()
        IMP.atual = ""


# --------------------------------------------------------------------------- #
# Rotas da importação
# --------------------------------------------------------------------------- #
@importacao.post("/sisgi/iniciar")
def api_sisgi_iniciar():
    if ocupado():
        return jsonify(erro="Já existe uma execução em andamento."), 409
    d = request.get_json()
    pasta = os.path.abspath(os.path.expanduser((d.get("pasta") or "").strip() or "."))
    if not (d.get("pasta") or "").strip():
        return jsonify(erro="Escolha a pasta onde estão os XMLs."), 400
    if not os.path.isdir(pasta):
        return jsonify(erro="Pasta não encontrada."), 400
    if not glob.glob(os.path.join(pasta, "*.xml")):
        return jsonify(erro="Não há arquivos .xml nessa pasta."), 400
    url = (d.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return jsonify(erro="Informe o endereço do SISGI começando com http:// ou https://"), 400
    mes = (d.get("mes") or "").strip() or None
    if mes and not (len(mes) == 7 and mes[4] == "-" and mes[:4].isdigit() and mes[5:].isdigit()):
        return jsonify(erro="Mês de competência inválido (use AAAA-MM)."), 400
    try:
        limite = int(d.get("limite")) if str(d.get("limite") or "").strip() else None
        lote = int(d.get("lote") or 20)
    except ValueError:
        return jsonify(erro="Limite/lote inválido."), 400
    if limite is not None and limite < 1:
        return jsonify(erro="O limite de arquivos deve ser 1 ou mais."), 400
    cfg = {"pasta": pasta, "url": url, "mes_filtro": mes, "limite": limite,
           "lote": min(max(lote, 1), 20),  # limite do sistema: 20 arquivos por vez
           "simular": bool(d.get("simular")), "reenviar": bool(d.get("reenviar")),
           "tempo_login": 300, "tempo_importar": 180}
    IMP.reset()
    IMP.status = "rodando"
    IMP.pasta = pasta
    IMP.simulado = cfg["simular"]
    threading.Thread(target=trabalho_importacao, args=(cfg,), daemon=True).start()
    return jsonify(ok=True)


@importacao.post("/sisgi/parar")
def api_sisgi_parar():
    if IMP.status == "rodando":
        IMP.status = "parando"
        IMP.stop.set()
        logi("Parando… vou fechar o navegador.", "aviso")
    return jsonify(ok=True)


@importacao.get("/sisgi/status")
def api_sisgi_status():
    desde = int(request.args.get("desde", 0))
    t0 = IMP.t0
    fim = IMP.t1 or time.time()
    with IMP.lock:
        logs = IMP.logs[desde:]
        n = len(IMP.logs)
    return jsonify(
        status=IMP.status, total=IMP.total, processadas=IMP.processadas,
        baixadas=IMP.baixadas, existentes=IMP.existentes, invalidas=IMP.invalidas,
        falhas=IMP.falhas, atual=IMP.atual, pasta=IMP.pasta, simulado=IMP.simulado,
        decorrido=int(fim - t0) if t0 else 0, logs=logs, n=n)


def nome_seguro(nome):
    nome = os.path.basename((nome or "").replace("\\", "/"))
    return "".join(c for c in nome if c not in '<>:"/\\|?*').strip(" .")


@importacao.post("/sisgi/xmls")
def api_sisgi_xmls():
    """Recebe XMLs pelo navegador e copia para a pasta de importação."""
    arqs = [a for a in request.files.getlist("arquivos") if a and a.filename]
    if not arqs:
        return jsonify(erro="Nenhum arquivo enviado."), 400
    pasta = (request.form.get("pasta") or "").strip() or str(Path.home() / "xmls_importar_sisgi")
    pasta = os.path.abspath(os.path.expanduser(pasta))
    try:
        os.makedirs(pasta, exist_ok=True)
    except OSError as e:
        return jsonify(erro=f"Não foi possível criar a pasta: {e}"), 400
    salvos, ignorados = 0, []
    for a in arqs:
        nome = nome_seguro(a.filename)
        if Path(nome).suffix.lower() != ".xml":
            ignorados.append(nome)
            continue
        a.save(os.path.join(pasta, nome))
        salvos += 1
    return jsonify(pasta=pasta, salvos=salvos, ignorados=ignorados[:20], n_ignorados=len(ignorados),
                   total=len(glob.glob(os.path.join(pasta, "*.xml"))))
