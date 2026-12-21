// Recolhe/expande o menu lateral.
// No computador a escolha fica guardada no navegador.
// No celular o menu fica só com os ícones e abre por cima do conteúdo.
const botaoMenu = document.getElementById("botaoMenu");
const raiz = document.documentElement;
const celular = window.matchMedia("(max-width: 760px)");

botaoMenu.addEventListener("click", function () {
  if (celular.matches) {
    raiz.classList.toggle("menu-aberto");
    return;
  }
  const recolhido = raiz.classList.toggle("menu-recolhido");
  localStorage.setItem("menu_recolhido", recolhido ? "1" : "0");
});

// Com o menu recolhido, clicar em qualquer espaço dele (fora dos links) reabre o menu
document.querySelector(".lateral").addEventListener("click", function (evento) {
  if (evento.target.closest("a, button")) return;
  if (celular.matches) {
    raiz.classList.add("menu-aberto");
  } else if (raiz.classList.contains("menu-recolhido")) {
    raiz.classList.remove("menu-recolhido");
    localStorage.setItem("menu_recolhido", "0");
  }
});

// No celular, fecha o menu ao tocar fora dele
document.addEventListener("click", function (evento) {
  if (raiz.classList.contains("menu-aberto") && !evento.target.closest(".lateral")) {
    raiz.classList.remove("menu-aberto");
  }
});

// Ao voltar para a tela grande, desfaz o menu aberto do celular
celular.addEventListener("change", function () {
  raiz.classList.remove("menu-aberto");
});

// Encerra a aplicação: desliga o servidor Flask e avisa que a aba pode ser fechada
const botaoEncerrar = document.getElementById("botaoEncerrar");

botaoEncerrar.addEventListener("click", async function () {
  const certeza = confirm(
    "Encerrar a aplicação?\n\nO servidor será desligado e qualquer processo em andamento será interrompido."
  );
  if (!certeza) return;

  botaoEncerrar.disabled = true;
  try {
    await fetch("/api/encerrar", { method: "POST" });
  } catch (erro) {
    // se o servidor cair antes de responder, a aplicação foi encerrada do mesmo jeito
  }

  document.title = "Aplicação encerrada";
  document.body.style.display = "block";  // tira o layout em grade (menu + conteúdo)
  document.body.innerHTML =
    '<div class="encerrada">' +
    "<h2>Aplicação encerrada</h2>" +
    "<p>O servidor foi desligado. Pode fechar esta aba.</p>" +
    "<p>Para usar de novo, abra o arquivo <b>iniciar.bat</b>.</p>" +
    "</div>";
});
