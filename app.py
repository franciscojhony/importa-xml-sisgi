from flask import Flask, render_template, request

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

# rota da página sobre
@app.route("/sobre")
def sobre():
    return render_template("sobre.html")

# rota da página contato (GET mostra o formulário, POST recebe os dados)
@app.route("/contato", methods=["GET", "POST"])
def contato():
    if request.method == "POST":
        nome = request.form["nome"]
        mensagem = request.form["mensagem"]
        return render_template("contato.html", enviado=True, nome=nome, mensagem=mensagem)

    return render_template("contato.html")


if __name__ == "__main__":
    app.run(debug=True)

