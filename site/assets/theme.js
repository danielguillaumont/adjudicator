// Runs before first paint (no flash): dark by default; a saved choice wins.
(function () {
  var theme = "dark";
  try {
    if (window.localStorage.getItem("adj-theme") === "light") theme = "light";
  } catch (e) {
    // storage blocked: keep the default
  }
  document.documentElement.setAttribute("data-theme", theme);
})();
