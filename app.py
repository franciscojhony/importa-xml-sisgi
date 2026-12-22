import os
import threading

from flask import Flask, jsonify, render_template, request

from categorizacao_sisgi import categorizacao
from download_xml import download
from importacao_sisgi import URL_SISGI_PADRAO, importacao

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024  # tamanho máximo de um envio: 300 MB
app.config["MAX_FORM_PARTS"] = 20000  # o padrão (1000) limitaria a quantidade de XMLs por envio

# liga as rotas /api/... que estão no download_xml.py, importacao_sisgi.py e categorizacao_sisgi.py
app.register_blueprint(download)
app.register_blueprint(importacao)
app.register_blueprint(categorizacao)


# rota da página inicial
@app.route("/")
def home():
    return render_template("home.html")

# rota da página baixar xml (baixa os XMLs pelas chaves de acesso de uma planilha)
@app.route("/baixar_xml")
def baixarxml():
    return render_template("baixar_xml.html")

# rota da página importar xml
@app.route("/importar_xml")
def importarxml():
    return render_template("importar_xml.html", url_sisgi=URL_SISGI_PADRAO)

# rota da página categorizar (dá categoria às despesas no SISGI)
@app.route("/categorizar")
def categorizar():
    return render_template("categorizar.html", url_sisgi=URL_SISGI_PADRAO)

# lê as experiências profissionais do experiencias.txt (blocos separados por linha em branco)
ARQUIVO_EXPERIENCIAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "experiencias.txt")
CAMPOS_EXPERIENCIA = {"período": "periodo", "periodo": "periodo", "cargo": "cargo",
                      "empresa": "empresa", "descrição": "descricao", "descricao": "descricao"}

def ler_experiencias():
    if not os.path.exists(ARQUIVO_EXPERIENCIAS):
        return []
    experiencias, atual = [], {}
    with open(ARQUIVO_EXPERIENCIAS, encoding="utf-8-sig") as arquivo:
        for linha in arquivo:
            linha = linha.strip()
            if linha.startswith("#"):
                continue
            if not linha:  # linha em branco fecha o bloco
                if atual:
                    experiencias.append(atual)
                atual = {}
                continue
            nome, separador, valor = linha.partition(":")
            campo = CAMPOS_EXPERIENCIA.get(nome.strip().lower())
            if separador and campo:
                atual[campo] = valor.strip()
            elif atual.get("descricao"):  # linha sem rótulo continua a descrição
                atual["descricao"] += " " + linha
    if atual:
        experiencias.append(atual)
    return experiencias

# rota da página sobre
@app.route("/sobre")
def sobre():
    return render_template("sobre.html", experiencias=ler_experiencias())

# rota da página contato (GET mostra o formulário, POST recebe os dados)
@app.route("/contato", methods=["GET", "POST"])
def contato():
    if request.method == "POST":
        nome = request.form["nome"]
        mensagem = request.form["mensagem"]
        return render_template("contato.html", enviado=True, nome=nome, mensagem=mensagem)

    return render_template("contato.html")

# encerra o servidor (botão "Encerrar aplicação" do menu lateral)
@app.route("/api/encerrar", methods=["POST"])
def encerrar():
    # espera um pouco antes de sair, para a resposta chegar ao navegador.
    # os._exit encerra o processo na hora; com debug=True o processo que vigia
    # as mudanças nos arquivos também termina, porque a saída não é a de "reiniciar" (código 3).
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(debug=True)

