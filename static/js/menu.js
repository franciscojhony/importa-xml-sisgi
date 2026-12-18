// Recolhe/expande o menu lateral e guarda a escolha no navegador
const botaoMenu = document.getElementById("botaoMenu");

botaoMenu.addEventListener("click", function () {
  const recolhido = document.documentElement.classList.toggle("menu-recolhido");
  localStorage.setItem("menu_recolhido", recolhido ? "1" : "0");
});
