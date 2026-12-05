"use strict";

/* ==========================================================================
   LeadPulse Harvester — Dashboard + Authentication
   Guest: 200 free leads. Account: admin approval + admin-assigned daily limit.
   Sessions are kept in localStorage so a page reload never loses the login.
   ========================================================================== */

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
  planSummary: document.getElementById("activePlanSummary"),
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
  nextPage: document.getElementById("nextPage"),
  historyList: document.getElementById("historyList"),
  historyCount: document.getElementById("historyCount"),
  refreshHistoryBtn: document.getElementById("refreshHistoryBtn")
};

const authEls = {
  signIn: document.getElementById("signInBtn"),
  signUp: document.getElementById("signUpBtn"),
  logout: document.getElementById("logoutBtn"),
  chip: document.getElementById("userChip"),
  avatar: document.getElementById("userAvatar"),
  name: document.getElementById("userName"),
  email: document.getElementById("userEmail"),
  banner: document.getElementById("authBanner"),
  modal: document.getElementById("loginModal"),
  form: document.getElementById("authForm"),
  close: document.getElementById("loginCloseBtn"),
  title: document.getElementById("loginTitle"),
  subtitle: document.getElementById("loginSubtitle"),
  msg: document.getElementById("loginMsg"),
  nameField: document.getElementById("loginNameField"),
  nameInput: document.getElementById("loginName"),
  emailInput: document.getElementById("loginEmail"),
  passwordInput: document.getElementById("loginPassword"),
  nameError: document.getElementById("loginNameError"),
  emailError: document.getElementById("loginEmailError"),
  passwordError: document.getElementById("loginPasswordError"),
  submit: document.getElementById("loginSubmit"),
  submitLabel: document.getElementById("loginSubmitLabel"),
  spinner: document.getElementById("loginSpinner"),
  toggleBtn: document.getElementById("loginToggleBtn"),
  toggleText: document.getElementById("loginToggleText"),
  togglePassword: document.getElementById("togglePasswordBtn"),
  eyeOpen: document.getElementById("eyeOpenIcon"),
  eyeClosed: document.getElementById("eyeClosedIcon")
};

const AUTH_TOKEN_KEY = "authToken";
const AUTH_EMAIL_KEY = "leadPulseEmail";
const CURRENT_JOB_KEY = "leadPulseCurrentJob";
const DEVICE_ID_KEY = "leadPulseDeviceId";
const API_BASE = String(window.LEADPULSE_API_BASE || "").trim().replace(/\/+$/, "");
const PAGE_SIZE = 7;

function apiUrl(path) {
  if (!path) return API_BASE || "/";
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

function getDeviceId() {
  let id = storageGet(DEVICE_ID_KEY);
  if (!id) {
    id = (window.crypto && typeof window.crypto.randomUUID === "function")
      ? window.crypto.randomUUID()
      : `dev_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
    storageSet(DEVICE_ID_KEY, id);
  }
  return id;
}

let currentJobId = sessionStorageGet(CURRENT_JOB_KEY);
let eventSource = null;
let allLeads = [];
let currentPage = 1;
let isScraping = false;

let authToken = storageGet(AUTH_TOKEN_KEY);
let currentUser = null;
let isApproved = false;
let loginMode = "login";
let authRefreshSeq = 0;
let authSubmitInFlight = false;

/* --------------------------------------------------------------------------
   Small helpers
   -------------------------------------------------------------------------- */

function storageGet(key) {
  try { return localStorage.getItem(key) || null; } catch { return null; }
}
function storageSet(key, value) {
  try { localStorage.setItem(key, value); } catch { }
}
function storageRemove(key) {
  try { localStorage.removeItem(key); } catch { }
}
function sessionStorageGet(key) {
  try { return sessionStorage.getItem(key) || null; } catch { return null; }
}
function sessionStorageSet(key, value) {
  try { sessionStorage.setItem(key, value); } catch { }
}
function sessionStorageRemove(key) {
  try { sessionStorage.removeItem(key); } catch { }
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, m => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
  }[m]));
}

function cleanDomain(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url || ""; }
}

function safeWebsiteUrl(url) {
  try {
    const parsed = new URL(url);
    return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : "";
  } catch { return ""; }
}

function log(msg, level = "INFO") {
  if (!els.log) return;
  const line = document.createElement("div");
  line.textContent = `[${level}] ${msg}`;
  if (level === "ERROR") line.className = "text-red-400";
  else if (level === "SUCCESS") line.className = "text-emerald-400";
  els.log.appendChild(line);
  els.log.scrollTop = els.log.scrollHeight;
}

async function apiJson(path, { method = "GET", body = null, token = null } = {}) {
  const headers = { "X-Device-Fingerprint": getDeviceId() };
  if (body !== null) headers["Content-Type"] = "application/json";
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let res;
  try {
    res = await fetch(apiUrl(path), {
      method,
      headers,
      body: body !== null ? JSON.stringify(body) : undefined
    });
  } catch {
    throw new Error("Cannot reach the server. Check your connection and try again.");
  }
  let data = null;
  try { data = await res.json(); } catch { data = null; }
  return { ok: res.ok, status: res.status, data };
}

function detailMessage(data, fallback) {
  const detail = data && data.detail;
  if (!detail) return (data && data.message) || fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map(item => item && item.msg ? item.msg : String(item)).join(" ") || fallback;
  }
  return detail.message || fallback;
}

function showToast(message, type = "info", timeout = 5000) {
  const container = document.getElementById("toastContainer");
  if (!container || !message) return;
  const palette = {
    success: { border: "border-emerald-200", text: "text-emerald-800", icon: "text-emerald-500", path: "M20 6 9 17l-5-5" },
    error: { border: "border-rose-200", text: "text-rose-800", icon: "text-rose-500", path: "M18 6 6 18M6 6l12 12" },
    warning: { border: "border-amber-200", text: "text-amber-900", icon: "text-amber-500", path: "M12 9v4m0 4h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" },
    info: { border: "border-blue-200", text: "text-blue-900", icon: "text-blue-500", path: "M12 16v-4m0-4h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z" }
  }[type] || null;
  const colors = palette || { border: "border-blue-200", text: "text-blue-900", icon: "text-blue-500", path: "M12 16v-4m0-4h.01M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z" };

  const toast = document.createElement("div");
  toast.className = `toast-in pointer-events-auto flex items-start gap-2.5 max-w-sm rounded-2xl border ${colors.border} bg-white px-4 py-3 shadow-xl`;
  toast.setAttribute("role", "status");
  toast.innerHTML = `
    <svg class="shrink-0 mt-0.5 ${colors.icon}" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${colors.path}"/></svg>
    <span class="text-xs font-medium leading-relaxed ${colors.text}">${escapeHtml(message)}</span>
    <button type="button" aria-label="Dismiss notification" class="shrink-0 ml-1 text-slate-400 hover:text-slate-600 cursor-pointer">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>
    </button>`;
  toast.querySelector("button").addEventListener("click", () => toast.remove());
  container.appendChild(toast);
  if (timeout > 0) setTimeout(() => toast.remove(), timeout);
}

function showCelebration({ title, body, variant = "success", buttonLabel = "Continue" }) {
  const modal = document.getElementById("celebrationModal");
  const titleEl = document.getElementById("celebrationTitle");
  const bodyEl = document.getElementById("celebrationBody");
  const closeBtn = document.getElementById("celebrationCloseBtn");
  const iconWrap = document.getElementById("celebrationIconWrap");
  if (!modal || !titleEl || !bodyEl) return;

  titleEl.textContent = title;
  bodyEl.textContent = body;
  if (closeBtn) closeBtn.textContent = buttonLabel;
  if (iconWrap) {
    iconWrap.className = variant === "info"
      ? "mx-auto w-14 h-14 rounded-2xl bg-blue-50 border border-blue-200 flex items-center justify-center text-blue-600"
      : "mx-auto w-14 h-14 rounded-2xl bg-emerald-50 border border-emerald-200 flex items-center justify-center text-emerald-600";
  }
  modal.classList.remove("hidden");
  modal.setAttribute("aria-hidden", "false");
}

function closeCelebration() {
  const modal = document.getElementById("celebrationModal");
  if (!modal) return;
  modal.classList.add("hidden");
  modal.setAttribute("aria-hidden", "true");
}

/* --------------------------------------------------------------------------
   Quota + header rendering
   -------------------------------------------------------------------------- */

function updateStartButton() {
  if (!els.start) return;
  const waitingForApproval = Boolean(authToken) && !isApproved;
  els.start.disabled = waitingForApproval;
  els.start.title = waitingForApproval ? "Waiting for admin approval" : "";
}

function setScrapingState(running) {
  isScraping = running;
  updateStartButton();
  els.stop.disabled = !running;
  els.status.textContent = running ? "Running" : "Idle";
  els.kpiStatus.textContent = running ? "Running" : "Idle";
}

function renderQuota(used, limit, approved) {
  if (!els.quota) return;
  if (!approved) els.quota.textContent = "Pending approval";
  else if (limit >= 1000000) els.quota.textContent = "Unlimited";
  else els.quota.textContent = `${used}/${limit} leads`;
  els.quota.title = approved
    ? `Used ${used} of ${limit >= 1000000 ? "unlimited" : limit} leads today`
    : "Your account is waiting for admin approval";
}

function renderAuthUI() {
  const signedIn = Boolean(authToken);
  if (authEls.signIn) authEls.signIn.classList.toggle("hidden", signedIn);
  if (authEls.signUp) authEls.signUp.classList.toggle("hidden", signedIn);
  if (authEls.logout) authEls.logout.classList.toggle("hidden", !signedIn);
  if (authEls.chip) {
    authEls.chip.classList.toggle("hidden", !signedIn);
    authEls.chip.classList.toggle("flex", signedIn);
  }

  if (signedIn) {
    const email = (currentUser && currentUser.email) || storageGet(AUTH_EMAIL_KEY) || "";
    const name = (currentUser && currentUser.name) || (email ? email.split("@")[0] : "Account");
    if (authEls.name) authEls.name.textContent = name;
    if (authEls.email) authEls.email.textContent = email;
    if (authEls.avatar) authEls.avatar.textContent = (name.trim()[0] || "U").toUpperCase();
    if (authEls.chip) authEls.chip.title = email;
  }

  if (authEls.banner) {
    if (!signedIn) {
      authEls.banner.classList.add("hidden");
    } else if (isApproved) {
      authEls.banner.classList.remove("hidden");
      authEls.banner.className = "w-full px-4 sm:px-6 py-2 text-xs font-semibold bg-emerald-50 text-emerald-700 border-t border-emerald-100";
      authEls.banner.textContent = "Approved account — you can start scraping.";
    } else {
      authEls.banner.classList.remove("hidden");
      authEls.banner.className = "w-full px-4 sm:px-6 py-2 text-xs font-semibold bg-amber-50 text-amber-800 border-t border-amber-100";
      authEls.banner.textContent = "Waiting for admin approval. This page unlocks automatically once the admin approves your account.";
    }
  }
  updateStartButton();
}

async function fetchGuestQuota() {
  try {
    const { ok, data } = await apiJson("/api/quota");
    if (!ok || !data || authToken) return;
    const used = Number(data.used ?? data.total_leads_scraped ?? 0);
    const limit = Number(data.limit || 25);
    const remaining = Math.max(0, limit - used);
    els.quota.textContent = data.is_limit_reached ? "Free limit reached" : `${remaining} free leads left`;
    els.quota.title = `Guest access — no sign-in needed. ${remaining} of ${limit} free leads remaining.`;
  } catch { }
}

async function fetchQuota() {
  if (authToken) return refreshAuthStatus();
  return fetchGuestQuota();
}

/* --------------------------------------------------------------------------
   Session handling
   -------------------------------------------------------------------------- */

function saveSession(token, user) {
  authToken = token;
  authRefreshSeq++;
  const email = (user && user.email) || "";
  currentUser = {
    email,
    name: (user && (user.name || user.full_name)) || (email ? email.split("@")[0] : "Account"),
    approved: Boolean(user && user.approved)
  };
  isApproved = currentUser.approved;
  storageSet(AUTH_TOKEN_KEY, token);
  if (email) storageSet(AUTH_EMAIL_KEY, email);
}

function clearSession() {
  authToken = null;
  currentUser = null;
  isApproved = false;
  authRefreshSeq++;
  storageRemove(AUTH_TOKEN_KEY);
  // The email is intentionally kept so the sign-in form stays pre-filled.
}

async function refreshAuthStatus({ notifyExpiry = false } = {}) {
  if (!authToken) {
    renderAuthUI();
    await fetchGuestQuota();
    return;
  }
  const token = authToken;
  const seq = ++authRefreshSeq;
  try {
    const { status, data } = await apiJson("/api/approval-status", { token });
    if (seq !== authRefreshSeq || token !== authToken) return; // stale response

    if (status === 401 || !data || data.authenticated === false) {
      clearSession();
      resetWorkspaceOnSignOut();
      renderAuthUI();
      await fetchGuestQuota();
      if (notifyExpiry) showToast("Your session expired. Please sign in again with the same email and password.", "warning", 7000);
      return;
    }

    const wasApproved = isApproved;
    currentUser = {
      email: data.email || "",
      name: data.name || (data.email ? data.email.split("@")[0] : "Account"),
      approved: Boolean(data.approved)
    };
    isApproved = currentUser.approved;
    if (currentUser.email) storageSet(AUTH_EMAIL_KEY, currentUser.email);
    renderAuthUI();
    renderQuota(Number(data.used || 0), Number(data.limit || 200), isApproved);

    if (!wasApproved && isApproved) {
      showCelebration({
        title: "Account Approved",
        body: "Admin approval is confirmed. Your workspace is unlocked and ready to harvest leads.",
        variant: "success",
        buttonLabel: "Start Scraping"
      });
      showToast("Your account is approved. You can start scraping now.", "success", 7000);
      log("Admin approval confirmed. Scraping unlocked.", "SUCCESS");
    }
  } catch {
    // Network/server problem: never destroy a valid session because of it.
  }
}

function resetWorkspaceOnSignOut() {
  if (eventSource) {
    eventSource.close();
    eventSource = null;
  }
  currentJobId = null;
  sessionStorageRemove(CURRENT_JOB_KEY);
  allLeads = [];
  currentPage = 1;
  if (els.tbody) els.tbody.innerHTML = "";
  if (els.empty) els.empty.textContent = "No leads yet. Start a scraping job to see results.";
  updateKpis();
  renderPage();
  if (els.leadsCount) els.leadsCount.textContent = "0";
  if (els.targetCount) els.targetCount.textContent = String(parseInt(els.target?.value || "50", 10) || 50);
  if (els.area) els.area.textContent = "No active job";
  if (els.status) els.status.textContent = "Idle";
  if (els.kpiStatus) els.kpiStatus.textContent = "Idle";
  if (els.progress) els.progress.style.width = "0%";
  if (els.planSummary) {
    els.planSummary.textContent = "";
    els.planSummary.classList.add("hidden");
  }
  if (els.log) els.log.innerHTML = "";
  if (els.historyList) {
    els.historyList.innerHTML = `<div class="col-span-full py-6 text-center text-xs text-slate-400">No saved searches yet.</div>`;
  }
  if (els.historyCount) els.historyCount.textContent = "0 searches";
  setScrapingState(false);
  loadSearchHistory();
}

function logout() {
  clearSession();
  resetWorkspaceOnSignOut();
  closeLoginModal();
  renderAuthUI();
  fetchGuestQuota();
  showToast("Signed out. Your account and approval are kept on the server.", "info");
}

/* --------------------------------------------------------------------------
   Auth modal
   -------------------------------------------------------------------------- */

function setAuthMessage(message, type = "info") {
  const box = authEls.msg;
  if (!box) return;
  if (!message) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  const styles = {
    error: "bg-rose-50 text-rose-700 border border-rose-200",
    success: "bg-emerald-50 text-emerald-700 border border-emerald-200",
    info: "bg-blue-50 text-blue-800 border border-blue-200",
    warning: "bg-amber-50 text-amber-800 border border-amber-200"
  };
  box.className = `rounded-xl px-3.5 py-3 text-xs font-medium leading-relaxed ${styles[type] || styles.info}`;
  box.textContent = message;
}

function setFieldError(input, errorEl, message) {
  if (!input || !errorEl) return;
  if (message) {
    errorEl.textContent = message;
    errorEl.classList.remove("hidden");
    input.classList.add("field-error");
    input.setAttribute("aria-invalid", "true");
  } else {
    errorEl.textContent = "";
    errorEl.classList.add("hidden");
    input.classList.remove("field-error");
    input.removeAttribute("aria-invalid");
  }
}

function clearFieldErrors() {
  setFieldError(authEls.nameInput, authEls.nameError, "");
  setFieldError(authEls.emailInput, authEls.emailError, "");
  setFieldError(authEls.passwordInput, authEls.passwordError, "");
}

function setLoginMode(mode) {
  loginMode = mode === "register" ? "register" : "login";
  const isRegister = loginMode === "register";
  if (authEls.nameField) {
    authEls.nameField.classList.toggle("hidden", !isRegister);
  }
  if (authEls.title) authEls.title.textContent = isRegister ? "Create your account" : "Welcome back";
  if (authEls.subtitle) {
    authEls.subtitle.textContent = isRegister
      ? "Free account — instant access with 1,000 leads/day"
      : "Sign in to continue to your dashboard";
  }
  if (authEls.submitLabel) authEls.submitLabel.textContent = isRegister ? "Create Account" : "Sign In";
  if (authEls.toggleText) authEls.toggleText.textContent = isRegister ? "Already have an account?" : "No account?";
  if (authEls.toggleBtn) authEls.toggleBtn.textContent = isRegister ? "Sign in instead" : "Create one";
  if (authEls.passwordInput) {
    authEls.passwordInput.setAttribute("autocomplete", isRegister ? "new-password" : "current-password");
  }
  clearFieldErrors();
}

function openLoginModal({ mode = "login", reason = "" } = {}) {
  const modal = authEls.modal;
  if (!modal) return;
  setLoginMode(mode);
  const savedEmail = (currentUser && currentUser.email) || storageGet(AUTH_EMAIL_KEY) || "";
  if (authEls.emailInput && savedEmail && !authEls.emailInput.value) {
    authEls.emailInput.value = savedEmail;
  }
  setAuthMessage(reason, "info");
  modal.classList.remove("hidden");
  modal.setAttribute("aria-hidden", "false");
  document.body.classList.add("overflow-hidden");
  setTimeout(() => {
    const target = loginMode === "register" && authEls.nameInput
      ? authEls.nameInput
      : (authEls.emailInput && !authEls.emailInput.value ? authEls.emailInput : authEls.passwordInput);
    if (target) target.focus();
  }, 60);
}

function closeLoginModal() {
  const modal = authEls.modal;
  if (!modal) return;
  modal.classList.add("hidden");
  modal.setAttribute("aria-hidden", "true");
  document.body.classList.remove("overflow-hidden");
  setAuthMessage("");
  clearFieldErrors();
}

function setAuthLoading(loading) {
  authSubmitInFlight = loading;
  if (authEls.submit) {
    authEls.submit.disabled = loading;
    authEls.submit.setAttribute("aria-busy", loading ? "true" : "false");
  }
  if (authEls.spinner) authEls.spinner.classList.toggle("hidden", !loading);
  if (authEls.toggleBtn) authEls.toggleBtn.disabled = loading;
  if (authEls.submitLabel && loading) {
    authEls.submitLabel.textContent = loginMode === "register" ? "Creating account…" : "Signing in…";
  } else if (authEls.submitLabel) {
    authEls.submitLabel.textContent = loginMode === "register" ? "Create Account" : "Sign In";
  }
}

function validateAuthForm() {
  clearFieldErrors();
  const email = (authEls.emailInput.value || "").trim().toLowerCase();
  const password = authEls.passwordInput.value || "";
  const name = (authEls.nameInput.value || "").trim();
  let firstInvalid = null;

  if (loginMode === "register" && !name) {
    setFieldError(authEls.nameInput, authEls.nameError, "Please enter your full name.");
    firstInvalid = firstInvalid || authEls.nameInput;
  }
  if (!email) {
    setFieldError(authEls.emailInput, authEls.emailError, "Email is required.");
    firstInvalid = firstInvalid || authEls.emailInput;
  } else if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(email)) {
    setFieldError(authEls.emailInput, authEls.emailError, "Enter a valid email address.");
    firstInvalid = firstInvalid || authEls.emailInput;
  }
  if (!password) {
    setFieldError(authEls.passwordInput, authEls.passwordError, "Password is required.");
    firstInvalid = firstInvalid || authEls.passwordInput;
  } else if (loginMode === "register" && password.length < 6) {
    setFieldError(authEls.passwordInput, authEls.passwordError, "Use at least 6 characters.");
    firstInvalid = firstInvalid || authEls.passwordInput;
  }

  if (firstInvalid) {
    firstInvalid.focus();
    return null;
  }
  return { email, password, name };
}

async function handleAuthSubmit(event) {
  event.preventDefault();
  if (authSubmitInFlight) return;
  setAuthMessage("");
  const values = validateAuthForm();
  if (!values) return;
  const { email, password, name } = values;
  setAuthLoading(true);

  try {
    if (loginMode === "register") {
      const reg = await apiJson("/api/auth/register", {
        method: "POST",
        body: { name, email, password }
      });
      if (reg.status === 409) {
        setLoginMode("login");
        setAuthMessage("This email is already registered. Sign in with your password to continue.", "info");
        return;
      }
      if (!reg.ok) {
        setAuthMessage(detailMessage(reg.data, "Registration failed. Please try again."), "error");
        return;
      }
      setAuthMessage("Account created. Signing you in…", "success");
    }

    const login = await apiJson("/api/auth/login", {
      method: "POST",
      body: { email, password }
    });
    if (!login.ok) {
      if (login.status === 401) {
        setAuthMessage("Invalid email or password. Check your details and try again.", "error");
        authEls.passwordInput.value = "";
        authEls.passwordInput.focus();
      } else {
        setAuthMessage(detailMessage(login.data, "Login failed. Please try again."), "error");
      }
      return;
    }

    const token = login.data && login.data.access_token;
    if (!token) {
      setAuthMessage("The server did not return a session. Please try again.", "error");
      return;
    }

    saveSession(token, (login.data && login.data.user) || { email, name });
    storageSet(AUTH_EMAIL_KEY, email);
    closeLoginModal();
    renderAuthUI();

    // Fire-and-forget: registers the approval request for the admin console.
    apiJson("/api/request-approval", { method: "POST", token }).catch(() => { });
    await refreshAuthStatus();

    if (isApproved) {
      showCelebration({
        title: `Welcome, ${currentUser ? currentUser.name : email}`,
        body: "You are signed in and your account is approved. Start harvesting leads now.",
        variant: "success",
        buttonLabel: "Let's Go"
      });
      showToast(`Welcome, ${currentUser ? currentUser.name : email}. Your account is approved — start scraping.`, "success", 6000);
    } else {
      showCelebration({
        title: "Signed In",
        body: "Your account is pending admin approval. This page unlocks automatically once approved.",
        variant: "info",
        buttonLabel: "Got It"
      });
      showToast("Signed in. Waiting for admin approval — this page unlocks automatically after approval.", "info", 7000);
    }
    log(`Signed in as ${email}. ${isApproved ? "Account approved." : "Waiting for admin approval."}`, "SUCCESS");
  } catch (err) {
    setAuthMessage(err.message || "Something went wrong. Please try again.", "error");
  } finally {
    setAuthLoading(false);
  }
}

/* --------------------------------------------------------------------------
   Scraping
   -------------------------------------------------------------------------- */

async function startScraping() {
  const prompt = els.prompt.value.trim();
  if (!prompt) {
    showToast("Please enter a search prompt first.", "warning");
    els.prompt.focus();
    return;
  }
  if (isScraping) return;
  if (authToken && !isApproved) {
    showToast("Your account is still waiting for admin approval.", "warning", 6000);
    return;
  }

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
  currentJobId = null;
  sessionStorageRemove(CURRENT_JOB_KEY);
  if (eventSource) {
    eventSource.close();
    eventSource = null;
  }
  if (isScraping && currentJobId) {
    await stopScraping();
    await new Promise(r => setTimeout(r, 350));
  }
  if (els.tbody) els.tbody.innerHTML = "";
  if (els.empty) els.empty.textContent = "Scraping in progress... Waiting for matching leads.";
  updateKpis();
  renderPage();
  els.leadsCount.textContent = "0";
  if (els.targetCount) els.targetCount.textContent = String(target);
  els.area.textContent = "Initializing AI planner...";
  if (els.planSummary) {
    els.planSummary.textContent = "";
    els.planSummary.classList.add("hidden");
  }
  els.progress.style.width = "0%";
  setScrapingState(true);
  els.status.textContent = "Starting";
  els.kpiStatus.textContent = "Starting";

  try {
    const { ok, status, data } = await apiJson("/api/scrape/start", {
      method: "POST",
      body,
      token: authToken
    });

    if (!ok) {
      const code = data && data.detail ? (data.detail.code || data.detail.status) : null;
      const message = detailMessage(data, "Failed to start scraping.");
      if (code === "LOGIN_REQUIRED" || code === "login_required") {
        openLoginModal({ mode: "login", reason: message });
        fetchGuestQuota();
      } else if (code === "PENDING_APPROVAL" || code === "pending_approval") {
        showToast(message, "warning", 6500);
        refreshAuthStatus();
      } else if (code === "LIMIT_REACHED" || code === "limit_reached") {
        showToast(message, "error", 7000);
        refreshAuthStatus();
      } else if (status === 401) {
        clearSession();
        renderAuthUI();
        openLoginModal({ mode: "login", reason: "Your session expired. Please sign in again." });
      } else {
        showToast(message, "error", 7000);
        log(message, "ERROR");
      }
      if (els.area) els.area.textContent = "No active job";
      if (els.empty && !allLeads.length) els.empty.textContent = "No leads yet. Start a scraping job to see results.";
      setScrapingState(false);
      return;
    }

    currentJobId = data.job_id;
    els.targetCount.textContent = data.target_leads || target;
    if (els.planSummary) {
      const f = data.filters || {};
      const parts = [];
      if (Array.isArray(data.keywords) && data.keywords.length) {
        parts.push(`Keyword: "${data.keywords.join(", ")}"`);
      }
      if (f.min_rating > 0 && f.max_rating != null) parts.push(`Rating ${f.min_rating}–${f.max_rating}★`);
      else if (f.max_rating != null) parts.push(`Rating ≤ ${f.max_rating}★`);
      else if (f.min_rating > 0) parts.push(`Rating ≥ ${f.min_rating}★`);
      if (f.min_reviews > 0 && f.max_reviews != null) parts.push(`Reviews ${f.min_reviews}–${f.max_reviews}`);
      else if (f.max_reviews != null) parts.push(`Reviews ≤ ${f.max_reviews}`);
      else if (f.min_reviews > 0) parts.push(`Reviews ≥ ${f.min_reviews}`);
      if (f.website_requirement === "no_website") parts.push("No Website");
      else if (f.website_requirement === "has_real_website") parts.push("Has Website");
      if (f.must_have_email) parts.push("Must Have Email");
      if (f.must_have_phone) parts.push("Must Have Phone");
      if (data.sub_locations_count) parts.push(`${data.sub_locations_count} zones`);
      els.planSummary.textContent = parts.join(" · ");
      els.planSummary.classList.toggle("hidden", !parts.length);
    }
    log(`Job ${currentJobId} launched. Sub-locations: ${data.sub_locations_count}`, "SUCCESS");
    connectStream(currentJobId);
  } catch (err) {
    showToast(err.message, "error");
    log(err.message, "ERROR");
    setScrapingState(false);
  }
}

function connectStream(jobId) {
  if (!jobId) return;
  currentJobId = jobId;
  sessionStorageSet(CURRENT_JOB_KEY, jobId);
  if (eventSource) eventSource.close();
  const streamParams = new URLSearchParams({ fp: getDeviceId() });
  if (authToken) streamParams.set("token", authToken);
  const stream = new EventSource(apiUrl(`/api/scrape/stream/${jobId}?${streamParams.toString()}`));
  eventSource = stream;
  setScrapingState(true);
  els.status.textContent = "Connecting";
  els.kpiStatus.textContent = "Connecting";
  let reconnectLogged = false;

  stream.onmessage = (e) => {
    let data;
    try { data = JSON.parse(e.data); } catch { return; }
    if (data.error) {
      log(data.error, "ERROR");
      showToast(data.error, "error");
      stream.close();
      if (eventSource === stream) eventSource = null;
      setScrapingState(false);
      return;
    }
    reconnectLogged = false;
    els.status.textContent = data.status || "Running";
    els.kpiStatus.textContent = data.status || "Running";
    els.area.textContent = data.current_area || "Processing...";
    els.leadsCount.textContent = Number(data.leads_count || 0);
    const target = data.target_leads || parseInt(els.target.value || "50", 10);
    els.targetCount.textContent = target;
    const leadCount = Number(data.leads_count || 0);
    const pct = target ? Math.min(100, (leadCount / target) * 100) : 0;
    els.progress.style.width = `${pct}%`;

    const newLeads = Array.isArray(data.new_leads) ? data.new_leads : [];
    newLeads.forEach(addLead);
    // The terminal event may also include the complete result for small jobs.
    if (Array.isArray(data.final_leads)) data.final_leads.forEach(addLead);

    // A terminal SSE batch can contain at most 50 leads. If it is full, keep
    // listening so a restored/reconnected feed does not stop after only 50.
    const moreTerminalBatches = data.done && newLeads.length >= 50;
    if (data.done && !moreTerminalBatches) {
      stream.close();
      if (eventSource === stream) eventSource = null;
      setScrapingState(false);
      els.status.textContent = "Idle";
      els.kpiStatus.textContent = data.status || "Completed";
      els.progress.style.width = `${pct}%`;
      const finalStatus = String(data.status || "completed");
      if (finalStatus === "failed") {
        log("Scraping job failed. Check the current status and try again.", "ERROR");
        showToast("Scraping job failed. Please try again.", "error", 7000);
      } else if (leadCount === 0) {
        const zeroMsg = data.message || "0 leads found matching your search criteria. Try broadening your location, category, or filters.";
        if (els.empty) {
          els.empty.textContent = zeroMsg;
        }
        log("Job finished, but no leads matched the search filters.", "INFO");
        showToast(zeroMsg, "warning", 7000);
      } else {
        log(`Job finished: ${leadCount} leads (${finalStatus}).`, "SUCCESS");
        showToast(`${leadCount} leads collected. CSV, JSON and XLSX downloads are ready.`, "success");
      }
      if (authToken) refreshAuthStatus();
      else fetchGuestQuota();
      loadSearchHistory();
    }
  };
  stream.onerror = () => {
    if (eventSource !== stream || reconnectLogged) return;
    reconnectLogged = true;
    els.status.textContent = "Reconnecting";
    els.kpiStatus.textContent = "Reconnecting";
    log("Stream interrupted. Reconnecting automatically...", "INFO");
  };
}

async function stopScraping() {
  if (!currentJobId) return;
  try {
    const { ok, data } = await apiJson(`/api/scrape/stop/${currentJobId}`, {
      method: "POST",
      token: authToken
    });
    if (!ok) {
      const msg = detailMessage(data, "Failed to stop scraping job.");
      showToast(msg, "error");
      log(msg, "ERROR");
      return;
    }
    log("Stop signal sent.", "SUCCESS");
  } catch (err) {
    log(err.message, "ERROR");
  }
}

async function download(format, jobIdOverride = null) {
  const targetJobId = jobIdOverride || currentJobId;
  if (!targetJobId) {
    showToast("No job to download yet. Run a scrape first.", "warning");
    return;
  }
  try {
    const dlHeaders = { "X-Device-Fingerprint": getDeviceId() };
    if (authToken) dlHeaders["Authorization"] = `Bearer ${authToken}`;
    const res = await fetch(apiUrl(`/api/scrape/download/${targetJobId}?format=${format}`), {
      headers: dlHeaders
    });
    if (!res.ok) {
      showToast("Download failed. Please try again.", "error");
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `leads_${targetJobId}.${format}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    log(`Downloaded ${format.toUpperCase()} file.`, "SUCCESS");
  } catch (err) {
    log(err.message, "ERROR");
  }
}

async function viewHistoryJob(jobId, jobStatus = "completed") {
  if (!jobId) return;
  try {
    const dlHeaders = { "X-Device-Fingerprint": getDeviceId() };
    if (authToken) dlHeaders["Authorization"] = `Bearer ${authToken}`;
    const res = await fetch(apiUrl(`/api/scrape/download/${jobId}?format=json`), {
      headers: dlHeaders
    });
    if (!res.ok) {
      showToast("Could not load leads for that search.", "error");
      return;
    }
    const leads = await res.json();
    if (!Array.isArray(leads)) return;
    currentJobId = jobId;
    sessionStorageSet(CURRENT_JOB_KEY, jobId);
    allLeads = leads;
    currentPage = 1;
    updateKpis();
    renderPage();
    els.leadsCount.textContent = String(leads.length);
    els.targetCount.textContent = String(leads.length || 0);
    els.status.textContent = jobStatus || "completed";
    els.kpiStatus.textContent = jobStatus || "completed";
    els.progress.style.width = "100%";
    log(`Loaded ${leads.length} saved leads from ${jobId}.`, "SUCCESS");
    if (els.feedCount) {
      els.feedCount.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  } catch (err) {
    showToast(err.message || "Failed to load saved leads.", "error");
  }
}

function formatDuration(seconds) {
  const s = Math.max(0, Math.round(Number(seconds || 0)));
  if (!s) return "—";
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m < 60) return rem ? `${m}m ${rem}s` : `${m}m`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

async function loadSearchHistory() {
  if (!els.historyList) return;
  const { ok, data } = await apiJson("/api/scrape/history?limit=15", { token: authToken });
  if (!ok || !data || !Array.isArray(data.jobs)) return;
  const jobs = data.jobs;
  if (els.historyCount) els.historyCount.textContent = `${jobs.length} search${jobs.length === 1 ? "" : "es"}`;
  if (!jobs.length) {
    els.historyList.innerHTML = `<div class="col-span-full py-6 text-center text-xs text-slate-400">No saved searches yet.</div>`;
    return;
  }
  els.historyList.innerHTML = jobs.map(j => {
    const st = String(j.status || "completed");
    const badgeCls = st === "completed"
      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
      : st === "running"
        ? "bg-blue-50 text-blue-700 border-blue-200"
        : st === "failed"
          ? "bg-rose-50 text-rose-700 border-rose-200"
          : "bg-slate-100 text-slate-700 border-slate-200";
    const dotCls = st === "completed"
      ? "bg-emerald-500"
      : st === "running"
        ? "bg-blue-500 animate-pulse"
        : st === "failed"
          ? "bg-rose-500"
          : "bg-slate-400";
    const created = j.created_at
      ? new Date(j.created_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
      : "";
    const keyword = j.keyword || j.prompt || j.job_id;
    const durText = formatDuration(j.duration_seconds);
    return `
      <div class="group rounded-2xl border border-blue-100/90 bg-white/95 p-4 shadow-sm hover:border-blue-300 hover:shadow-soft hover:-translate-y-0.5 transition-all duration-200 flex flex-col justify-between gap-3.5">
        <div>
          <div class="flex items-start justify-between gap-2">
            <h3 class="font-headline text-[15px] font-bold text-slate-900 leading-snug line-clamp-2" title="${escapeHtml(j.prompt || keyword)}">${escapeHtml(keyword)}</h3>
            <span class="shrink-0 inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-semibold border ${badgeCls}">
              <span class="w-1.5 h-1.5 rounded-full ${dotCls}"></span>
              ${escapeHtml(st)}
            </span>
          </div>
          <p class="text-[11px] font-medium text-slate-400 mt-1.5">${escapeHtml(created || "Recent")}</p>
        </div>

        <div class="grid grid-cols-2 gap-2 rounded-xl bg-slate-50/90 border border-slate-100 px-3 py-2.5">
          <div>
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Leads</p>
            <p class="font-headline text-base font-extrabold text-blue-700 mt-0.5">${Number(j.leads_count || 0)}</p>
          </div>
          <div>
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Duration</p>
            <p class="font-mono text-xs font-semibold text-slate-700 mt-1">${escapeHtml(durText)}</p>
          </div>
        </div>

        <div class="flex items-center gap-1.5">
          <button type="button" data-hist-view="${escapeHtml(j.job_id)}" data-hist-status="${escapeHtml(st)}" class="flex-1 px-3 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold shadow-sm transition-colors cursor-pointer">View Leads</button>
          <button type="button" data-hist-dl="csv" data-hist-job="${escapeHtml(j.job_id)}" class="px-2.5 py-2 rounded-xl border border-blue-200 bg-white hover:bg-blue-50 text-[11px] font-bold text-blue-800 transition-colors cursor-pointer">CSV</button>
          <button type="button" data-hist-dl="json" data-hist-job="${escapeHtml(j.job_id)}" class="px-2.5 py-2 rounded-xl border border-blue-200 bg-white hover:bg-blue-50 text-[11px] font-bold text-blue-800 transition-colors cursor-pointer">JSON</button>
          <button type="button" data-hist-dl="xlsx" data-hist-job="${escapeHtml(j.job_id)}" class="px-2.5 py-2 rounded-xl border border-blue-200 bg-white hover:bg-blue-50 text-[11px] font-bold text-blue-800 transition-colors cursor-pointer">XLSX</button>
        </div>
      </div>
    `;
  }).join("");
}

/* --------------------------------------------------------------------------
   Leads table
   -------------------------------------------------------------------------- */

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

function formatSocialBadges(socials) {
  if (!socials || typeof socials !== "object") return `<span class="text-slate-400">—</span>`;
  const defs = [
    ["facebook", "FB", "bg-blue-50 text-blue-700 border-blue-200"],
    ["instagram", "IG", "bg-pink-50 text-pink-700 border-pink-200"],
    ["linkedin", "LI", "bg-sky-50 text-sky-700 border-sky-200"],
    ["whatsapp", "WA", "bg-emerald-50 text-emerald-700 border-emerald-200"]
  ];
  const links = [];
  for (const [key, label, cls] of defs) {
    const safe = safeWebsiteUrl(socials[key]);
    if (safe) {
      links.push(`<a href="${escapeHtml(safe)}" target="_blank" rel="noopener noreferrer" class="inline-block px-1.5 py-0.5 rounded border text-[10px] font-bold hover:opacity-80 ${cls}">${label}</a>`);
    }
  }
  return links.length ? `<div class="flex items-center gap-1">${links.join("")}</div>` : `<span class="text-slate-400">—</span>`;
}

function firstSocialLink(socials) {
  if (!socials || typeof socials !== "object") return null;
  for (const k of ["facebook", "instagram", "linkedin", "whatsapp"]) {
    const safe = safeWebsiteUrl(socials[k]);
    if (safe) return { label: k.charAt(0).toUpperCase() + k.slice(1), url: safe };
  }
  return null;
}

function renderPage() {
  if (!els.tbody) return;
  els.tbody.innerHTML = "";
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageLeads = allLeads.slice(start, start + PAGE_SIZE);
  for (const lead of pageLeads) {
    const website = safeWebsiteUrl(lead.website_url);
    const socialOnly = !website && lead.website_status === "Social Link Only" ? firstSocialLink(lead.social_links) : null;
    const websiteHtml = website
      ? `<a href="${escapeHtml(website)}" target="_blank" rel="noopener noreferrer" class="hover:underline">${escapeHtml(cleanDomain(website))}</a>${lead.website_status === "Dead / Unreachable Website" ? ` <span class="ml-1 px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 text-[10px] font-semibold">Unreachable</span>` : ""}`
      : socialOnly
        ? `<a href="${escapeHtml(socialOnly.url)}" target="_blank" rel="noopener noreferrer" class="text-indigo-700 hover:underline">${escapeHtml(socialOnly.label)} (Social)</a>`
        : `<span class="text-slate-400">${escapeHtml(lead.website_status === "No Website" ? "No Website (Maps)" : (lead.website_status || "—"))}</span>`;
    const socialsHtml = formatSocialBadges(lead.social_links);
    const cmsHtml = lead.cms_tech
      ? `<span class="inline-block px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200 text-[11px] font-semibold">${escapeHtml(lead.cms_tech)}</span>`
      : `<span class="text-slate-400">—</span>`;
    const addrText = lead.address || lead.neighborhood || "—";
    const ratingText = lead.rating != null
      ? `${lead.rating}★${lead.reviews_count ? ` (${lead.reviews_count})` : ""}`
      : "";
    const tr = document.createElement("tr");
    tr.className = "lead-row transition";
    tr.innerHTML = `
      <td class="px-3 py-2 font-semibold text-slate-800 whitespace-nowrap max-w-[180px] truncate" title="${escapeHtml(lead.name || "")}">${escapeHtml(lead.name || "")}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap max-w-[140px] truncate" title="${escapeHtml(lead.category || "")}">${escapeHtml(lead.category || "")}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap">${escapeHtml(lead.phone || "")}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap max-w-[200px] truncate" title="${escapeHtml(addrText)}">${escapeHtml(addrText)}</td>
      <td class="px-3 py-2 text-blue-700 whitespace-nowrap max-w-[160px] truncate">${websiteHtml}</td>
      <td class="px-3 py-2 whitespace-nowrap">${socialsHtml}</td>
      <td class="px-3 py-2 whitespace-nowrap">${cmsHtml}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap max-w-[220px] truncate">${escapeHtml((lead.emails || []).join(", "))}</td>
      <td class="px-3 py-2 text-slate-600 whitespace-nowrap">${escapeHtml(ratingText)}</td>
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

async function checkHealth() {
  try {
    const res = await fetch(apiUrl("/health"));
    if (res.ok) {
      els.health.textContent = "Online";
      els.health.className = "hidden sm:inline-flex px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200";
    } else {
      els.health.textContent = "Offline";
      els.health.className = "hidden sm:inline-flex px-3 py-1.5 rounded-full text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200";
    }
  } catch {
    els.health.textContent = "Offline";
    els.health.className = "hidden sm:inline-flex px-3 py-1.5 rounded-full text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200";
  }
}

/* --------------------------------------------------------------------------
   Event wiring + init
   -------------------------------------------------------------------------- */

els.start.addEventListener("click", startScraping);
els.stop.addEventListener("click", stopScraping);
if (els.clearLog) els.clearLog.addEventListener("click", () => { if (els.log) els.log.innerHTML = ""; });
document.querySelectorAll(".downloadBtn").forEach(btn => {
  btn.addEventListener("click", () => download(btn.dataset.format));
});
if (els.prevPage) els.prevPage.addEventListener("click", () => { if (currentPage > 1) { currentPage--; renderPage(); } });
if (els.nextPage) els.nextPage.addEventListener("click", () => {
  const totalPages = Math.max(1, Math.ceil(allLeads.length / PAGE_SIZE));
  if (currentPage < totalPages) { currentPage++; renderPage(); }
});

if (authEls.form) authEls.form.addEventListener("submit", handleAuthSubmit);
if (authEls.signIn) authEls.signIn.addEventListener("click", () => openLoginModal({ mode: "login" }));
if (authEls.signUp) authEls.signUp.addEventListener("click", () => openLoginModal({ mode: "register" }));
if (authEls.logout) authEls.logout.addEventListener("click", logout);
if (authEls.close) authEls.close.addEventListener("click", closeLoginModal);
if (authEls.toggleBtn) {
  authEls.toggleBtn.addEventListener("click", () => {
    if (authSubmitInFlight) return;
    setLoginMode(loginMode === "login" ? "register" : "login");
    setAuthMessage("");
  });
}
if (authEls.modal) {
  authEls.modal.addEventListener("click", (event) => {
    if (event.target === authEls.modal) closeLoginModal();
  });
}
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (authEls.modal && !authEls.modal.classList.contains("hidden")) closeLoginModal();
    const celeb = document.getElementById("celebrationModal");
    if (celeb && !celeb.classList.contains("hidden")) closeCelebration();
  }
});
const celebrationCloseBtn = document.getElementById("celebrationCloseBtn");
if (celebrationCloseBtn) celebrationCloseBtn.addEventListener("click", closeCelebration);
const celebrationModalEl = document.getElementById("celebrationModal");
if (celebrationModalEl) {
  celebrationModalEl.addEventListener("click", (event) => {
    if (event.target === celebrationModalEl) closeCelebration();
  });
}
if (authEls.togglePassword) {
  authEls.togglePassword.addEventListener("click", () => {
    const showing = authEls.passwordInput.type === "text";
    authEls.passwordInput.type = showing ? "password" : "text";
    authEls.togglePassword.setAttribute("aria-label", showing ? "Show password" : "Hide password");
    if (authEls.eyeOpen) authEls.eyeOpen.classList.toggle("hidden", !showing);
    if (authEls.eyeClosed) authEls.eyeClosed.classList.toggle("hidden", showing);
  });
}
[authEls.emailInput, authEls.passwordInput, authEls.nameInput].forEach(input => {
  if (!input) return;
  input.addEventListener("input", () => {
    const errorEl = input === authEls.emailInput ? authEls.emailError
      : input === authEls.passwordInput ? authEls.passwordError
        : authEls.nameError;
    setFieldError(input, errorEl, "");
  });
});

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

setInterval(() => {
  if (document.hidden) return;
  if (authToken) refreshAuthStatus({ notifyExpiry: true });
  else fetchGuestQuota();
}, 5000);

let siteContent = null;

function applySiteContent(cfg) {
  if (!cfg || typeof cfg !== "object") return;
  siteContent = cfg;

  const aboutBtnTop = document.getElementById("aboutToolBtn");
  if (aboutBtnTop) {
    aboutBtnTop.classList.toggle("hidden", cfg.show_about_section === false);
  }

  const footer = document.getElementById("siteFooter");
  if (footer) {
    footer.classList.toggle("hidden", cfg.show_footer === false);
    const tagEl = document.getElementById("footerTagline");
    const aboutBtn = document.getElementById("footerAboutBtn");
    const contactBtn = document.getElementById("footerContactBtn");
    const yrEl = document.getElementById("footerYear");
    if (tagEl) tagEl.textContent = cfg.footer_tagline || "";
    if (aboutBtn) aboutBtn.classList.toggle("hidden", cfg.show_about_page === false);
    if (contactBtn) contactBtn.classList.toggle("hidden", cfg.show_contact_page === false);
    if (yrEl) yrEl.textContent = String(new Date().getFullYear());
  }
}

async function loadSiteContent() {
  const { ok, data } = await apiJson("/api/site-content");
  if (ok && data) applySiteContent(data);
}

function openInfoModal(kind) {
  const modal = document.getElementById("infoModal");
  const titleEl = document.getElementById("infoModalTitle");
  const bodyEl = document.getElementById("infoModalBody");
  if (!modal || !titleEl || !bodyEl) return;
  const cfg = siteContent || {};

  if (kind === "about_tool") {
    titleEl.textContent = cfg.about_tool_title || "About This Tool";
    const feats = String(cfg.about_tool_features || "").split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    const examples = String(cfg.about_tool_examples || "").split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    bodyEl.innerHTML = `
      <p class="text-sm text-slate-700 leading-relaxed">${escapeHtml(cfg.about_tool_summary || "")}</p>
      ${cfg.about_tool_sources ? `
        <div class="rounded-xl bg-blue-50/80 border border-blue-100 px-4 py-3 text-xs text-slate-700 leading-relaxed">
          ${escapeHtml(cfg.about_tool_sources)}
        </div>
      ` : ""}
      <div class="rounded-xl border border-slate-100 bg-slate-50/80 p-4 space-y-2">
        <p class="text-[11px] font-bold uppercase tracking-wider text-slate-500">How It Works in 3 Simple Steps</p>
        <p class="text-xs text-slate-700"><strong>1. Type what you need:</strong> Enter the business type and city in plain English (for example, <em>"Plumbers in Dallas, TX"</em>).</p>
        <p class="text-xs text-slate-700"><strong>2. Choose options:</strong> Pick how many leads you want, and keep <em>Website Deep Scraping</em> on if you want public emails and social links.</p>
        <p class="text-xs text-slate-700"><strong>3. Download your list:</strong> Watch leads appear live and export them anytime as CSV, JSON, or Excel (XLSX).</p>
      </div>
      ${feats.length ? `
        <div>
          <p class="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-2">What You Get</p>
          <ul class="space-y-1.5 text-xs text-slate-700">
            ${feats.map(line => `
              <li class="flex items-start gap-2">
                <span class="mt-0.5 shrink-0 w-4 h-4 rounded-full bg-emerald-100 text-emerald-700 flex items-center justify-center text-[10px] font-bold">✓</span>
                <span>${escapeHtml(line)}</span>
              </li>
            `).join("")}
          </ul>
        </div>
      ` : ""}
      ${examples.length ? `
        <div>
          <p class="text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-2">Try an Example (Click to Fill Search Box)</p>
          <div id="modalExampleChips" class="flex flex-wrap gap-2">
            ${examples.map(ex => `
              <button type="button" data-example-prompt="${escapeHtml(ex)}" class="px-3 py-1.5 rounded-xl border border-blue-200 bg-blue-50/70 hover:bg-blue-100 text-xs font-medium text-blue-800 transition-colors cursor-pointer text-left">${escapeHtml(ex)}</button>
            `).join("")}
          </div>
        </div>
      ` : ""}
    `;
  } else if (kind === "pricing") {
    titleEl.textContent = "Plans & Licensing";
    bodyEl.innerHTML = `
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <div class="rounded-2xl border border-slate-200 bg-slate-50 p-4 space-y-2">
          <p class="font-bold text-slate-900 text-sm">Free Trial (Guest)</p>
          <p class="text-slate-600">Test the tool right away with no sign-in required.</p>
          <ul class="space-y-1 text-slate-700">
            <li>✓ Up to 25 free trial leads</li>
            <li>✓ Live preview &amp; CSV/JSON/XLSX export</li>
            <li>✓ Website &amp; public email finder</li>
          </ul>
        </div>
        <div class="rounded-2xl border border-blue-200 bg-blue-50/70 p-4 space-y-2">
          <p class="font-bold text-blue-900 text-sm">Pro / One-Off License</p>
          <p class="text-blue-800">Built for agencies &amp; B2B outreach teams.</p>
          <ul class="space-y-1 text-blue-900">
            <li>✓ 500 – 5,000+ leads per day</li>
            <li>✓ Deep website email, socials &amp; CMS</li>
            <li>✓ Full saved search history &amp; priority workers</li>
          </ul>
        </div>
      </div>
      <p class="text-xs text-slate-500">Create an account or contact us for instant license activation.</p>
    `;
  } else if (kind === "privacy") {
    titleEl.textContent = "Privacy Policy & UK GDPR Notice";
    bodyEl.innerHTML = `
      <p class="text-xs text-slate-600 leading-relaxed">LeadPulse Harvester collects only publicly listed business contact information from Google Maps and public business websites.</p>
      <div class="rounded-xl border border-amber-200 bg-amber-50/80 p-3.5 text-xs text-amber-900 leading-relaxed">
        <strong>UK GDPR &amp; Sole Trader Notice:</strong> Some sole traders publish personal-format emails (such as Gmail or Hotmail) on their public business listings. Under UK GDPR, these may constitute personal data. Users are responsible as data controllers for ensuring lawful basis (e.g. B2B legitimate interest), providing an opt-out on outreach, and honoring removal requests.
      </div>
      <p class="text-xs text-slate-600 leading-relaxed">Account emails and search history are stored securely for your workspace only and are cleared from your browser immediately when you sign out.</p>
    `;
  } else if (kind === "terms") {
    titleEl.textContent = "Terms of Service";
    bodyEl.innerHTML = `
      <p class="text-xs text-slate-600 leading-relaxed">By using LeadPulse Harvester, you agree to use exported business data responsibly for lawful B2B research and outreach in compliance with applicable data protection and anti-spam laws (including UK GDPR, PECR, and CAN-SPAM).</p>
      <p class="text-xs text-slate-600 leading-relaxed">Email addresses shown are public emails discovered on business websites and are not SMTP bounce-verified.</p>
    `;
  } else if (kind === "about") {
    titleEl.textContent = cfg.about_page_title || "About";
    const paras = String(cfg.about_page_body || "").split(/\n+/).map(s => s.trim()).filter(Boolean);
    bodyEl.innerHTML = paras.map(p => `<p>${escapeHtml(p)}</p>`).join("") || `<p>LeadPulse Harvester</p>`;
  } else {
    titleEl.textContent = cfg.contact_page_title || "Contact Us";
    const rows = [];
    if (cfg.contact_email) {
      rows.push(`<div class="rounded-xl border border-slate-100 bg-slate-50 px-4 py-3"><p class="text-[11px] font-bold uppercase tracking-wider text-slate-400">Email</p><a href="mailto:${escapeHtml(cfg.contact_email)}" class="text-sm font-semibold text-blue-700 hover:underline">${escapeHtml(cfg.contact_email)}</a></div>`);
    }
    if (cfg.contact_phone) {
      rows.push(`<div class="rounded-xl border border-slate-100 bg-slate-50 px-4 py-3"><p class="text-[11px] font-bold uppercase tracking-wider text-slate-400">Phone</p><p class="text-sm font-semibold text-slate-800">${escapeHtml(cfg.contact_phone)}</p></div>`);
    }
    if (cfg.contact_whatsapp) {
      rows.push(`<div class="rounded-xl border border-slate-100 bg-slate-50 px-4 py-3"><p class="text-[11px] font-bold uppercase tracking-wider text-slate-400">WhatsApp</p><p class="text-sm font-semibold text-slate-800">${escapeHtml(cfg.contact_whatsapp)}</p></div>`);
    }
    if (cfg.contact_address) {
      rows.push(`<div class="rounded-xl border border-slate-100 bg-slate-50 px-4 py-3"><p class="text-[11px] font-bold uppercase tracking-wider text-slate-400">Location</p><p class="text-sm font-semibold text-slate-800">${escapeHtml(cfg.contact_address)}</p></div>`);
    }
    bodyEl.innerHTML = `
      <p>${escapeHtml(cfg.contact_page_intro || "")}</p>
      <div class="grid grid-cols-1 gap-2.5">${rows.join("")}</div>
    `;
  }
  modal.classList.remove("hidden");
  modal.setAttribute("aria-hidden", "false");
}

function closeInfoModal() {
  const modal = document.getElementById("infoModal");
  if (!modal) return;
  modal.classList.add("hidden");
  modal.setAttribute("aria-hidden", "true");
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  loadSiteContent();
  if (authToken) refreshAuthStatus();
  else fetchGuestQuota();
});

window.closeLoginModal = closeLoginModal;
window.openLoginModal = openLoginModal;

renderAuthUI();
checkHealth();
loadSiteContent();
fetchGuestQuota();
refreshAuthStatus().finally(() => loadSearchHistory());
const footerPricingBtn = document.getElementById("footerPricingBtn");
const footerAboutBtn = document.getElementById("footerAboutBtn");
const footerPrivacyBtn = document.getElementById("footerPrivacyBtn");
const footerTermsBtn = document.getElementById("footerTermsBtn");
const footerContactBtn = document.getElementById("footerContactBtn");
const infoModalCloseBtn = document.getElementById("infoModalCloseBtn");
const infoModal = document.getElementById("infoModal");
if (footerPricingBtn) footerPricingBtn.addEventListener("click", () => openInfoModal("pricing"));
if (footerAboutBtn) footerAboutBtn.addEventListener("click", () => openInfoModal("about"));
if (footerPrivacyBtn) footerPrivacyBtn.addEventListener("click", () => openInfoModal("privacy"));
if (footerTermsBtn) footerTermsBtn.addEventListener("click", () => openInfoModal("terms"));
if (footerContactBtn) footerContactBtn.addEventListener("click", () => openInfoModal("contact"));
if (infoModalCloseBtn) infoModalCloseBtn.addEventListener("click", closeInfoModal);
if (infoModal) infoModal.addEventListener("click", (e) => { if (e.target === infoModal) closeInfoModal(); });
try {
  const urlPrompt = new URLSearchParams(window.location.search).get("prompt");
  if (urlPrompt && els.prompt) {
    els.prompt.value = urlPrompt;
    els.prompt.focus();
  }
} catch (_) {}
if (els.refreshHistoryBtn) {
  els.refreshHistoryBtn.addEventListener("click", loadSearchHistory);
}
if (els.historyList) {
  els.historyList.addEventListener("click", (e) => {
    const viewBtn = e.target.closest("[data-hist-view]");
    if (viewBtn) {
      viewHistoryJob(viewBtn.dataset.histView, viewBtn.dataset.histStatus);
      return;
    }
    const dlBtn = e.target.closest("[data-hist-dl]");
    if (dlBtn) {
      download(dlBtn.dataset.histDl, dlBtn.dataset.histJob);
    }
  });
}
if (currentJobId) {
  log(`Restoring job ${currentJobId} and its lead feed...`);
  connectStream(currentJobId);
} else {
  apiJson("/api/scrape/active", { token: authToken }).then(({ ok, data }) => {
    if (ok && data && data.job && data.job.job_id) {
      log(`Re-attaching to running job ${data.job.job_id}...`);
      connectStream(data.job.job_id);
    } else {
      log("Dashboard ready. Enter a prompt and start scraping.");
    }
  }).catch(() => {
    log("Dashboard ready. Enter a prompt and start scraping.");
  });
}
