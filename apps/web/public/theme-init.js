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
  // Promote preloaded font stylesheets once they arrive. Done in this external
  // script instead of an inline onload attribute, which the page CSP blocks.
  try {
    var links = document.querySelectorAll('link[rel="preload"][as="style"]');
    for (var i = 0; i < links.length; i++) {
      (function (link) {
        var promote = function () {
          link.rel = "stylesheet";
        };
        if (link.sheet) {
          promote();
        } else {
          link.addEventListener("load", promote);
        }
      })(links[i]);
    }
  } catch (error) {
    /* non-critical: the noscript fallback covers scripts-off */
  }
})();
