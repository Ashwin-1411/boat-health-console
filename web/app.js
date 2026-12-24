// Phase 1: show the result of GET /health, which nginx proxies to the API.
// Loaded as a separate file because the Content-Security-Policy blocks inline scripts.

const statusEl = document.getElementById("status");
const resultEl = document.getElementById("result");

async function check() {
  try {
    const response = await fetch("/health", { cache: "no-store" });
    const body = await response.json();
    statusEl.textContent = response.ok ? "OK" : "PROBLEM (HTTP " + response.status + ")";
    resultEl.textContent = JSON.stringify(body, null, 2);
  } catch (error) {
    statusEl.textContent = "UNREACHABLE";
    resultEl.textContent = String(error);
  }
}

check();
setInterval(check, 2000);
