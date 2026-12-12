// Configure this URL when hosting /frontend separately on Cloudflare Pages.
// Leave empty ("") when frontend and backend are served from the same domain.
(function () {
  if (window.LEADPULSE_API_BASE) return;
  var host = (window.location && window.location.hostname || "").toLowerCase();
  if (
    host === "leadpulse.devs.li" ||
    host === "www.leadpulse.devs.li" ||
    host === "leadpluseharvesterpro.devs.li" ||
    host.endsWith(".pages.dev")
  ) {
    window.LEADPULSE_API_BASE = "https://api.leadpluseharvesterpro.devs.li";
  } else {
    window.LEADPULSE_API_BASE = "";
  }
})();
