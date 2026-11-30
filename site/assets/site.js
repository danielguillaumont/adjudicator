// The light/dark toggle. No other script on the site.
(function () {
  var button = document.getElementById("theme-toggle");
  if (!button) return;
  var root = document.documentElement;
  var meta = document.querySelector('meta[name="theme-color"]');

  function render() {
    var light = root.getAttribute("data-theme") === "light";
    button.setAttribute("aria-pressed", light ? "true" : "false");
    button.querySelector(".theme-label").textContent = "Light theme";
    if (meta) meta.setAttribute("content", light ? "#f1ece1" : "#0b0d0e");
  }

  button.addEventListener("click", function () {
    var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
    root.setAttribute("data-theme", next);
    try {
      window.localStorage.setItem("adj-theme", next);
    } catch (e) {
      // storage blocked: the choice lasts for this page only
    }
    render();
  });
  render();
})();
