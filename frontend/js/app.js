const els = {
  prompt: document.getElementById("promptInput"),
  target: document.getElementById("targetInput"),
  provider: document.getElementById("providerSelect"),
  scrape: document.getElementById("scrapeToggle"),
  mustEmail: document.getElementById("mustEmailToggle"),
  start: document.getElementById("startBtn"),
  stop: document.getElementById("stopBtn"),
  status: document.getElementById("statusText"),
  area: document.getElementById("currentArea"),
  progress: document.getElementById("progressBar"),
  leadsCount: document.getElementById("leadsCount"),
  targetCount: document.getElementById("targetCount"),
  health: document.getElementById("healthBadge"),
  quota: document.getElementById("quotaBadge"),
  kpiLeads: document.getElementById("kpiLeads"),
  kpiEmails: document.getElementById("kpiEmails"),
  kpiWebsites: document.getElementById("kpiWebsites"),
  kpiStatus: document.getElementById("kpiStatus"),
  tbody: document.getElementById("leadsTableBody"),
  empty: document.getElementById("emptyState"),
  feedCount: document.getElementById("feedCount"),
  log: document.getElementById("logBox"),
  clearLog: document.getElementById("clearLogBtn"),
  pageInfo: document.getElementById("pageInfo"),
  prevPage: document.getElementById("prevPage"),
  nextPage: document.getElementById("nextPage")
};

let currentJobId = null;
let eventSource = null;
let allLeads = [];
let authToken = localStorage.getItem("authToken") || null;
let currentUser = null;
let loginMode = "login"; // or "register"
let isApproved = false;
const PAGE_SIZE = 7;
let currentPage = 1;

function log(msg, level = "INFO") {
  if (!els.log) return;
  const line = document.createElement("div");
  line.textContent = `[${level}] ${msg}`;
  if (level === "ERROR") line.className = "text-red-400";
  else if (level === "SUCCESS") line.className = "text-emerald-400";
  els.log.appendChild(line);
  els.log.scrollTop = els.log.scrollHeight;
}

function setScrapingState(running) {
  els.start.disabled = running || (!!authToken && !isApproved);
  els.stop.disabled = !running;
  els.status.textContent = running ? "Running" : "Idle";
  els.kpiStatus.textContent = running ? "Running" : "Idle";
  if (!running) {
    els.progress.style.width = "0%";
  }
}

function updateKpis() {
  els.kpiLeads.textContent = allLeads.length;
  els.kpiEmails.textContent = allLeads.filter(l => l.emails && l.emails.length).length;
  els.kpiWebsites.textContent = allLeads.filter(l => l.website_status === "Has Own Website").length;
  els.feedCount.textContent = `${allLeads.length} leads`;
  els.empty.style.display = allLeads.length ? "none" : "block";
}

function addLead(lead) {
  if (allLeads.some(l => l.place_id === lead.place_id)) return;
  allLeads.push(lead);
  updateKpis();
  renderPage();
}

function renderPage() {
  if (!els.tbody) return;
  els.tbody.innerHTML = "";
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageLeads = allLeads.slice(start, start + PAGE_SIZE);
  for (const lead of pageLeads) {
    const tr = document.createElement("tr");
    tr.className = "lead-row transition";
    tr.innerHTML = `
      <td class="px-3 py-2 font-semibold text-slate-800 whitespace-nowrap max-w-[180px] truncate">${escapeHtml(lead.name || "")}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap max-w-[140px] truncate">${escapeHtml(lead.category || "")}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap">${escapeHtml(lead.phone || "")}</td>
      <td class="px-3 py-2 text-blue-700 whitespace-nowrap max-w-[160px] truncate">${lead.website_url ? `<a href="${lead.website_url}" target="_blank" class="hover:underline">${escapeHtml(cleanDomain(lead.website_url))}</a>` : escapeHtml(lead.website_status || "")}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap max-w-[220px] truncate">${escapeHtml((lead.emails || []).join(", "))}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap">${lead.rating != null ? lead.rating : ""}</td>
    `;
    els.tbody.appendChild(tr);
  }
  els.empty.style.display = allLeads.length ? "none" : "block";
  const totalPages = Math.max(1, Math.ceil(allLeads.length / PAGE_SIZE));
  if (currentPage > totalPages) currentPage = totalPages;
  if (els.pageInfo) els.pageInfo.textContent = `Page ${currentPage} of ${totalPages} (${allLeads.length} leads)`;
  if (els.prevPage) els.prevPage.disabled = currentPage <= 1;
  if (els.nextPage) els.nextPage.disabled = currentPage >= totalPages;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[m]));
}

function cleanDomain(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

async function checkHealth() {
  try {
    const res = await fetch("/health");
    if (res.ok) {
      els.health.textContent = "Online";
      els.health.className = "px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200";
    } else {
      els.health.textContent = "Offline";
    }
  } catch {
    els.health.textContent = "Offline";
  }
}

function authHeaders(extra = {}) {
  return authToken ? { ...extra, "Authorization": `Bearer ${authToken}` } : extra;
}

async function fetchQuota() {
  try {
    const res = await fetch("/api/quota", { headers: authHeaders() });
    if (!res.ok) return;
    const q = await res.json();
    const used = Number(q.used ?? q.total_leads_scraped ?? 0);
    const limit = Number(q.limit || 200);
    if (q.is_authenticated) {
      if (!q.approved) {
        els.quota.textContent = "Pending approval";
      } else if (limit >= 1000000) {
        els.quota.textContent = "Unlimited";
      } else {
        els.quota.textContent = `${used}/${limit} leads`;
      }
    } else {
      els.quota.textContent = q.is_limit_reached ? "Free limit reached" : "200 lead free";
    }
    els.quota.title = `Used ${used} of ${limit} leads today`;
  } catch {}
}

async function startScraping() {
  const prompt = els.prompt.value.trim();
  if (!prompt) { log("Please enter a search prompt.", "ERROR"); return; }
  const target = parseInt(els.target.value || "50", 10);
  const body = {
    prompt,
    provider: els.provider.value || null,
    target_leads: target,
    scrape_website: els.scrape.checked,
    must_have_email: els.mustEmail.checked,
    audit_seo: false
  };
  log("Launching scraping job...");
  allLeads = [];
  currentPage = 1;
  if (els.tbody) els.tbody.innerHTML = "";
  renderPage();
  setScrapingState(true);
  els.status.textContent = "Starting";
  els.kpiStatus.textContent = "Starting";
  try {
    const res = await fetch("/api/scrape/start", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body)
    });
    const data = await res.json();
    if (!res.ok) {
      const code = data.detail?.code || data.detail?.status;
      if (code === "LOGIN_REQUIRED" || code === "login_required") {
        openLoginModal();
        setScrapingState(false);
        fetchQuota();
        return;
      }
      if (code === "PENDING_APPROVAL" || code === "pending_approval") {
        alert("Waiting for admin approval. You cannot scrape until approved.");
        setScrapingState(false);
        return;
      }
      if (code === "LIMIT_REACHED" || code === "limit_reached") {
        alert(data.detail?.message || "Daily limit reached. Ask the admin to increase your limit.");
        setScrapingState(false);
        fetchQuota();
        return;
      }
      if (res.status === 401) {
        localStorage.removeItem("authToken");
        authToken = null;
        updateAuthStatus();
        openLoginModal();
        setScrapingState(false);
        return;
      }
      log(data.detail || "Failed to start scraping", "ERROR");
      setScrapingState(false);
      return;
    }
    currentJobId = data.job_id;
    els.targetCount.textContent = data.target_leads || target;
    log(`Job ${currentJobId} launched. Sub-locations: ${data.sub_locations_count}`, "SUCCESS");
    connectStream(currentJobId);
  } catch (err) {
    log(err.message, "ERROR");
    setScrapingState(false);
  }
}

function connectStream(jobId) {
  if (eventSource) eventSource.close();
  eventSource = new EventSource(`/api/scrape/stream/${jobId}`);
  eventSource.onmessage = (e) => {
    let data;
    try { data = JSON.parse(e.data); } catch { return; }
    if (data.error) { log(data.error, "ERROR"); return; }
    els.status.textContent = data.status || "Running";
    els.kpiStatus.textContent = data.status || "Running";
    els.area.textContent = data.current_area || "Processing...";
    els.leadsCount.textContent = data.leads_count || allLeads.length;
    const target = data.target_leads || parseInt(els.target.value || "50", 10);
    els.targetCount.textContent = target;
    const pct = target ? Math.min(100, (data.leads_count / target) * 100) : 0;
    els.progress.style.width = `${pct}%`;
    if (Array.isArray(data.new_leads)) {
      data.new_leads.forEach(addLead);
    }
    if (data.done) {
      eventSource.close();
      eventSource = null;
      setScrapingState(false);
      log(`Job finished with status: ${data.status}`, "SUCCESS");
    }
  };
  eventSource.onerror = () => {
    log("Stream connection error.", "ERROR");
  };
}

async function stopScraping() {
  if (!currentJobId) return;
  try {
    await fetch(`/api/scrape/stop/${currentJobId}`, { method: "POST" });
    log("Stop signal sent.", "SUCCESS");
  } catch (err) {
    log(err.message, "ERROR");
  }
}

async function download(format) {
  if (!currentJobId) { log("No job to download.", "ERROR"); return; }
  try {
    const res = await fetch(`/api/scrape/download/${currentJobId}?format=${format}`);
    if (!res.ok) { log("Download failed.", "ERROR"); return; }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `leads_${currentJobId}.${format}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    log(`Downloaded ${format.toUpperCase()} file.`, "SUCCESS");
  } catch (err) {
    log(err.message, "ERROR");
  }
}

els.start.addEventListener("click", startScraping);
els.stop.addEventListener("click", stopScraping);
if (els.clearLog) els.clearLog.addEventListener("click", () => { if (els.log) els.log.innerHTML = ""; });
document.querySelectorAll(".downloadBtn").forEach(btn => {
  btn.addEventListener("click", () => download(btn.dataset.format));
});
if (els.prevPage) els.prevPage.addEventListener("click", () => { if (currentPage > 1) { currentPage--; renderPage(); } });
if (els.nextPage) els.nextPage.addEventListener("click", () => { const totalPages = Math.max(1, Math.ceil(allLeads.length / PAGE_SIZE)); if (currentPage < totalPages) { currentPage++; renderPage(); } });

const examplePrompts = [
  "Roofing contractors in Little Rock 50 leads",
  "Dentists in Miami with websites",
  "Software companies in Dhaka without websites",
  "Cafes in London with email",
  "Plumbers in Chicago 100 leads"
];
let exampleIndex = 0;
setInterval(() => {
  if (els.prompt && !els.prompt.value) {
    exampleIndex = (exampleIndex + 1) % examplePrompts.length;
    els.prompt.setAttribute("placeholder", examplePrompts[exampleIndex]);
  }
}, 3000);

function openLoginModal() {
  const m = document.getElementById("loginModal");
  if (m) m.classList.remove("hidden");
}
function closeLoginModal() {
  const m = document.getElementById("loginModal");
  if (m) m.classList.add("hidden");
}
const loginSubmit = document.getElementById("loginSubmit");
const loginToggleBtn = document.getElementById("loginToggleBtn");
const loginName = document.getElementById("loginName");
if (loginToggleBtn) {
  loginToggleBtn.addEventListener("click", () => {
    loginMode = loginMode === "login" ? "register" : "login";
    if (loginMode === "register") {
      loginName.classList.remove("hidden");
      loginSubmit.textContent = "Create Account";
      loginToggleBtn.textContent = "Sign In";
      document.getElementById("loginToggleText").textContent = "Have an account?";
      const title = document.getElementById("loginTitle");
      if (title) title.textContent = "Create Account";
    } else {
      loginName.classList.add("hidden");
      loginSubmit.textContent = "Sign In";
      loginToggleBtn.textContent = "Create one";
      document.getElementById("loginToggleText").textContent = "No account?";
      const title = document.getElementById("loginTitle");
      if (title) title.textContent = "Sign In";
    }
  });
}
if (loginSubmit) {
  loginSubmit.addEventListener("click", async () => {
    const email = document.getElementById("loginEmail").value.trim();
    const password = document.getElementById("loginPassword").value;
    const name = document.getElementById("loginName").value.trim();
    const msg = document.getElementById("loginMsg");
    try {
      if (loginMode === "register") {
        const res = await fetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, email, password })
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Register failed");
        msg.textContent = "Account created. Now sign in.";
        loginMode = "login";
        loginName.classList.add("hidden");
        loginSubmit.textContent = "Sign In";
        loginToggleBtn.textContent = "Create one";
        document.getElementById("loginToggleText").textContent = "No account?";
        return;
      }
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Login failed");
      authToken = data.access_token;
      currentUser = data.user;
      localStorage.setItem("authToken", authToken);
      try { await fetch("/api/request-approval", { method: "POST", headers: { "Authorization": `Bearer ${authToken}` } }); } catch {}
      closeLoginModal();
      await updateAuthStatus();
    } catch (err) {
      if (msg) msg.textContent = err.message;
    }
  });
}

const signInBtn = document.getElementById("signInBtn");
if (signInBtn) signInBtn.addEventListener("click", openLoginModal);

async function updateAuthStatus() {
  const banner = document.getElementById("authBanner");
  const signInBtn = document.getElementById("signInBtn");
  const quotaBadge = document.getElementById("quotaBadge");
  if (!authToken) {
    if (banner) banner.classList.add("hidden");
    if (signInBtn) {
      signInBtn.textContent = "Sign In";
      signInBtn.onclick = openLoginModal;
    }
    els.start.disabled = false;
    isApproved = false;
    fetchQuota();
    return;
  }
  try {
    const res = await fetch("/api/approval-status", { headers: authHeaders() });
    if (res.status === 401) {
      localStorage.removeItem("authToken");
      authToken = null;
      currentUser = null;
      await updateAuthStatus();
      return;
    }
    const data = await res.json();
    isApproved = !!data.approved;
    const used = Number(data.used || 0);
    const limit = Number(data.limit || 200);

    if (banner) {
      banner.classList.remove("hidden");
      if (isApproved) {
        banner.textContent = limit >= 1000000
          ? "Approved. You can scrape unlimited leads."
          : `Approved. You can scrape up to ${limit.toLocaleString()} leads per day.`;
        banner.className = "w-full px-4 sm:px-6 py-2 text-xs font-semibold bg-emerald-50 text-emerald-700";
      } else {
        banner.textContent = "Waiting for admin approval. Scraping disabled until approved.";
        banner.className = "w-full px-4 sm:px-6 py-2 text-xs font-semibold bg-amber-50 text-amber-800";
      }
    }
    if (signInBtn) {
      signInBtn.textContent = "Logout";
      signInBtn.onclick = () => {
        localStorage.removeItem("authToken");
        authToken = null;
        currentUser = null;
        updateAuthStatus();
      };
    }
    if (quotaBadge) {
      if (!isApproved) quotaBadge.textContent = "Pending approval";
      else if (limit >= 1000000) quotaBadge.textContent = "Unlimited";
      else quotaBadge.textContent = `${used}/${limit} leads`;
      quotaBadge.title = `Used ${used} of ${limit} leads today`;
    }
    els.start.disabled = !isApproved;
  } catch {}
}

setInterval(() => {
  if (authToken) updateAuthStatus();
  else fetchQuota();
}, 5000);

checkHealth();
fetchQuota();
updateAuthStatus();
log("Dashboard ready. Enter a prompt and start scraping.");