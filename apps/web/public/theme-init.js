// Set the theme before first paint so a reload never flashes the wrong surface.
// External file because the page CSP (script-src 'self') blocks inline scripts.
(function () {
  try {
    var choice = localStorage.getItem("hb-theme");
    var dark =
      choice === "dark" ||
      (choice !== "light" &&
        window.matchMedia("(prefers-color-scheme: dark)").matches);
    if (dark) document.documentElement.classList.add("dark");
  } catch (error) {
    /* storage may be unavailable; the light theme is a safe default */
  }
})();
