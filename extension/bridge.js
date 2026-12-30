(() => {
  "use strict";

  function announceReady() {
    try {
      document.documentElement.dataset.campusAiExt = "ready";
      window.postMessage({ type: "CAMPUS_AI_EXT_READY", version: "1.2.0" }, "*");
    } catch (_) {}
  }

  announceReady();
  document.addEventListener("DOMContentLoaded", announceReady);

  // Forward background sync completion notifications back into Campus AI web app
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.type === "CAMPUS_AI_SYNC_COMPLETE") {
      window.postMessage(msg, "*");
    }
  });

  window.addEventListener("message", (event) => {
    if (event.source !== window || !event.data) return;

    if (event.data.type === "CAMPUS_AI_EXT_PING") {
      announceReady();
      return;
    }

    if (event.data.type === "CAMPUS_AI_SET_SESSION") {
      chrome.runtime.sendMessage(
        {
          type: "SET_CAMPUS_AI_SESSION",
          apiBase: String(event.data.apiBase || window.location.origin),
          tenantId: String(event.data.tenantId || "klu"),
          token: String(event.data.token || ""),
        },
        (resp) => {
          if (resp && resp.sync) {
            window.postMessage({ type: "CAMPUS_AI_SYNC_RESULT", sync: resp.sync }, "*");
          }
        }
      );
      return;
    }

    if (event.data.type === "CAMPUS_AI_SYNC_ALL_KLERP") {
      chrome.runtime.sendMessage({ type: "SYNC_ALL_KLERP" }, (resp) => {
        window.postMessage({ type: "CAMPUS_AI_SYNC_RESULT", sync: resp || {} }, "*");
      });
      return;
    }

    if (event.data.type === "CAMPUS_AI_OPEN_ERP") {
      const url = String(event.data.url || "");
      if (!url.startsWith("https://newerp.kluniversity.in/")) return;
      chrome.runtime.sendMessage({
        type: "OPEN_KLERP_URL",
        url,
        title: String(event.data.title || "KL ERP"),
      });
    }
  });
})();
