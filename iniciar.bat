@echo off
rem Inicia o servidor do importa-xml-sisgi sem precisar do VS Code.
rem Basta dar dois cliques neste arquivo.

rem vai para a pasta onde este .bat esta (funciona mesmo se for chamado de outro lugar)
cd /d "%~dp0"

title Importa XML SISGI - servidor

rem cria o ambiente virtual se ainda nao existir
if not exist ".venv\Scripts\python.exe" (
    echo Criando ambiente virtual .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo.
        echo ERRO: nao foi possivel criar o .venv. Verifique se o Python esta instalado e no PATH.
        pause
        exit /b 1
    )
    echo Instalando dependencias ...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo ERRO ao instalar as dependencias.
        pause
        exit /b 1
    )
)

rem abre o navegador alguns segundos depois, quando o servidor ja estiver de pe
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:5000"

echo.
echo Servidor rodando em http://127.0.0.1:5000
echo Para parar, feche esta janela ou aperte Ctrl+C.
echo.

".venv\Scripts\python.exe" app.py

rem encerrado pelo botao "Encerrar aplicacao" (codigo 0): fecha a janela sozinho.
rem se o servidor cair por erro, mantem a janela aberta para ler a mensagem.
if errorlevel 1 pause
