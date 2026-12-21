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
  if (evento.target.closest("a, #botaoMenu")) return;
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
