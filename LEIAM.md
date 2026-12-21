# Importa XML SISGI

Aplicação web local, feita em Python com Flask, que automatiza a importação de XMLs de notas fiscais eletrônicas (NF-e) no **SISGI**.

Em vez de enviar os arquivos manualmente, em grupos de até 20 e separados por mês, você escolhe os XMLs e o programa faz os envios em uma janela do Google Chrome.

> Este projeto foi criado especificamente para o SISGI, mas pode ser adaptado para outros sistemas. Veja [Como adaptar para outro sistema](#como-adaptar-para-outro-sistema).

## O que o sistema faz

- Recebe os XMLs pelo navegador (clicando ou arrastando) ou usa uma pasta que já existe no computador.
- Lê a data de emissão de cada nota e agrupa os arquivos por mês, porque o SISGI só aceita notas do mês de competência.
- Envia os arquivos em lotes de até 20.
- Permite filtrar por mês de competência e limitar a quantidade de arquivos.
- Tem um modo de simulação, que mostra o que seria enviado sem abrir o Chrome.
- Mostra o andamento, as mensagens do SISGI e os arquivos com erro.
- Registra o que já foi enviado, para não repetir na próxima importação.

O login no SISGI é feito pela própria pessoa, na janela do Chrome. O programa não pede nem armazena usuário e senha.

## Requisitos

- Python 3.10 ou superior
- Google Chrome
- Acesso ao SISGI, com usuário e senha próprios

O projeto foi desenvolvido e usado no Windows.

## Instalação

No PowerShell:

```powershell
git clone https://github.com/franciscojhony/importa-xml-sisgi.git
cd importa-xml-sisgi
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## Como usar

1. Inicie o programa:

   ```powershell
   .venv\Scripts\python app.py
   ```

2. Acesse <http://127.0.0.1:5000/importar_xml>.
3. Escolha os XMLs ou informe a pasta onde eles estão. Só são lidos os arquivos que estão diretamente na pasta, não os das subpastas.
4. Se quiser, filtre por mês ou limite a quantidade de arquivos.
5. Informe o endereço da lista de despesas do SISGI. O campo vem vazio na primeira vez, e o navegador guarda o último endereço usado. Confira se é o de homologação ou o de produção.
6. Marque **Apenas simular** e clique em **Importar** para conferir o plano.
7. Desmarque a simulação e clique em **Importar** de novo.
8. Faça o login na janela do Chrome em até 5 minutos. O programa continua sozinho quando a lista de despesas aparecer.
9. No final, clique em **OK** no aviso do Chrome para fechá-lo.

Na primeira vez, teste na homologação com um limite pequeno de arquivos.

## Baixar XML pela chave de acesso

Antes de importar, a página **Baixar XML** (<http://127.0.0.1:5000/baixar_xml>) baixa os XMLs do site consultadanfe.com a partir das chaves de acesso de uma planilha.

1. Escolha a planilha (.xlsx, .xlsm ou .csv) e confirme a coluna da chave (o programa sugere a que tem chaves de 44 dígitos).
2. Informe a linha inicial e a final. A linha 1 é a primeira nota; o cabeçalho não conta.
3. Escolha a pasta onde salvar os XMLs. Cada um é salvo como `<chave>.xml`, e as chaves já baixadas nessa pasta são puladas.
4. Clique em **Baixar**. Uma janela do Chrome abre sozinha. Não a feche. Se aparecer a verificação anti-robô (Cloudflare), resolva na própria janela.

- Rode em lotes pequenos (30 a 50 notas). As pausas entre as notas ficam em **Opções avançadas**.
- Para tentar de novo só as que falharam, execute o mesmo intervalo outra vez.
- **Apenas simular** mostra o que seria baixado, sem abrir o Chrome.
- O site gratuito só entrega notas recentes (cerca de 3 meses), limita a quantidade por dia, e o XML gerado não tem validade fiscal.
- Depois, use a mesma pasta na página **Importar XML**: se ela ainda não tiver uma pasta salva, já vem com a do download.

## Categorizar no SISGI

Depois de importar as notas, a página **Categorizar** (<http://127.0.0.1:5000/categorizar>) dá categoria e subcategoria aos itens pela **descrição do produto**, usando a planilha `categorias_despesas.xlsx`, na pasta do programa.

1. **Planilha:** cada linha da aba *PALAVRAS-CHAVE* diz "se a descrição tiver esta palavra, use esta categoria e subcategoria". Clique em **Abrir no Excel** para editar (a aba *LEIA-ME* explica as regras), salve, feche e clique em **Conferir**. Em **Testar uma descrição** você vê qual categoria uma descrição receberia. Não renomeie nem mova o arquivo.
   - **Nova palavra-chave:** informe a palavra, escolha a categoria e a subcategoria (as listas vêm da aba *CATEGORIAS*) e clique em **Adicionar**. A planilha precisa estar fechada no Excel. Palavra-chave repetida não é gravada.
2. **Quais itens:** *Sem categoria* (o normal), *Sem subcategoria*, *Sugeridas pelo SISGI* ou *Corrigir todos os itens*. O botão **Ajuda** explica cada opção. Dá para filtrar por descrição, mês e escola, e limitar a quantidade.
3. Clique em **Categorizar** e faça o login na janela do Chrome. O programa lê os itens, escolhe a categoria e grava pelo próprio SISGI, com o seu usuário.

- **"Apenas simular" vem marcado:** lê o SISGI e gera o relatório sem gravar nada. Confira antes de gravar.
- Itens que nenhuma palavra-chave reconhece **não são alterados**.
- Cada execução gera um relatório Excel em `relatorios_categorizacao/`, com o que foi feito item por item e, na aba *SEM REGRA*, as descrições não reconhecidas.
- Só uma automação roda por vez: enquanto houver um download, uma importação ou uma categorização em andamento, as outras não começam.

## Cuidados

- **Resposta do SISGI não significa sucesso.** Um lote é registrado como enviado quando o SISGI responde, mesmo que a resposta seja uma mensagem de erro. Leia as linhas `SISGI: ...` no andamento.
- **Falta de resposta não significa falha.** Se o SISGI não responder em 3 minutos, o lote aparece como erro e será enviado de novo na próxima importação. Confira antes no SISGI se as notas já chegaram.
- **Para reenviar arquivos**, apague os nomes deles do `sisgi_importados.txt`, que fica na pasta dos XMLs. Para reenviar todos, marque **Reenviar também os já enviados**.
- **Não altere arquivos `.py` durante uma importação.** O Flask está em modo de depuração, reinicia quando o código muda e interrompe o envio.
- **Use somente no próprio computador.** A aplicação não tem login e permite navegar pelas pastas da máquina. Não a publique na internet nem na rede.
- **Não envie XMLs reais nem os relatórios de categorização para o repositório.** Eles contêm dados fiscais.

## Configuração opcional

Variáveis de ambiente:

| Variável | Para que serve |
|---|---|
| `NFE_SISGI_URL` | Endereço padrão da lista de despesas do SISGI |
| `NFE_SITE_URL` | Site usado pela página Baixar XML (padrão: `https://consultadanfe.com/`) |
| `NFE_CHROME_BINARY` | Caminho do Chrome, se ele não for encontrado automaticamente |
| `NFE_CHROMEDRIVER` | Caminho do ChromeDriver, se não quiser usar o que o Selenium obtém |
| `NFE_HEADLESS` | Com o valor `1`, abre o Chrome invisível. Só para testes automatizados, pois impede o login manual |

## Estrutura do projeto

| Caminho | Conteúdo |
|---|---|
| `app.py` | Inicia o Flask e define as páginas |
| `download_xml.py` | Rotas `/api/baixar/...`, leitura da planilha de chaves e download pelo consultadanfe.com |
| `importacao_sisgi.py` | Rotas `/api/...`, leitura dos XMLs e automação do Chrome |
| `categorizacao_sisgi.py` | Rotas `/api/cat/...` e automação da categorização |
| `categorizador.py` | Regras de palavras-chave e leitura/gravação da planilha |
| `categorias_despesas.xlsx` | Planilha de palavras-chave usada na categorização |
| `templates/` | Páginas HTML |
| `static/` | CSS e JavaScript |
| `requirements.txt` | Dependências do Python |

As páginas Sobre e Contato ainda são modelos. O formulário de contato não salva nem envia as mensagens.

## Como adaptar para outro sistema

A automação serve para sistemas web que recebem arquivos por um formulário. Quase toda a adaptação fica em `importacao_sisgi.py`:

| O que mudar | Onde |
|---|---|
| Endereço do sistema | `URL_SISGI_PADRAO` |
| Como reconhecer que o login foi feito | `login_ok`, que procura o botão `btnAbrirImportarXml` |
| Como abrir o formulário de envio | `abrir_modal` |
| Campos e botão do formulário | `executar_importacao`, nos IDs `modal_competencia`, `modal_arquivos_xml` e `btnConfirmarImportarXml` |
| Como ler a resposta do sistema | `executar_importacao` e `mensagens_da_pagina` |
| Como agrupar os arquivos | `mes_emissao` e `planejar_importacao` |
| Limite de arquivos por lote | `api_sisgi_iniciar` e o campo `iLote` em `templates/importar_xml.html` |

Para descobrir os IDs do outro sistema, clique com o botão direito no campo e escolha **Inspecionar**. Os textos da tela ficam em `templates/importar_xml.html`.

Antes de automatizar outro sistema, verifique se você tem autorização e se as regras de uso permitem.
