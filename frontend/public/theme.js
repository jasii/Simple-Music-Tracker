// Apply the saved color mode before paint to avoid a flash.
(function () {
  try {
    var saved = localStorage.getItem("chakra-ui-color-mode") || localStorage.getItem("theme");
    if (saved) document.documentElement.classList.toggle("dark", saved === "dark");
  } catch (e) {}
})();
