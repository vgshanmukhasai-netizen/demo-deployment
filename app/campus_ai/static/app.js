(() => {
  "use strict";

  // ======================== APPLICATION STATE ========================
  const state = {
    token: sessionStorage.getItem("campus_ai_token") || "",
    user: null,
    universities: [],
    selectedTenantId: "klu",
    selectedUniversity: null,
    authChannel: "authorized_directory",
    challengeId: "",
    dashboardData: null,
    activeService: null,
    chatHistory: [],
    erpPortalData: null,
    activeErpModule: "fee_payments",
    syncAdminTenantId: "klu",
    saLogFilter: "",
    chatLanguage: "en",
    autoSpeakTts: false,
    activeAiTab: "predictions",
    currentInterviewQid: "sde-1",
    interviewIndex: 0,
    latestAtsResume: "",
  };

  const $ = (id) => document.getElementById(id);
  const views = ["landing", "login", "student", "erp-portal", "register", "sync-admin", "superadmin"];

  function showToast(message, kind = "info") {
    const box = $("toast-container");
    const item = document.createElement("div");
    item.className = `toast ${kind}`;
    item.textContent = message;
    box.appendChild(item);
    setTimeout(() => item.remove(), 4600);
  }

  // ======================== KL ERP SESSION BRIDGE (CHROME/EDGE EXTENSION + BOOKMARKLET) ========================
  let klerpExtReady = document.documentElement.dataset.campusAiExt === "ready";

  function syncSessionToExtension() {
    if (!state.token) return;
    try {
      window.postMessage(
        {
          type: "CAMPUS_AI_SET_SESSION",
          apiBase: window.location.origin,
          tenantId: state.selectedTenantId || (state.user && state.user.tenant_id) || "klu",
          token: state.token,
          expectedRollNo: (state.user && state.user.external_id) || "",
        },
        "*"
      );
    } catch (_) {}
  }

  async function refreshActiveStudentViewsFromMongo(silent = false) {
    if (!state.token || !state.user || !["student", "faculty"].includes(state.user.role)) return;
    const tid = state.selectedTenantId || state.user.tenant_id || "klu";
    try {
      const refreshed = await api(`/api/tenants/${encodeURIComponent(tid)}/erp/refresh`, { method: "POST" });
      if (refreshed.student) {
        state.user = refreshed.student;
        updateSessionBar();
        if ($("stu-name")) $("stu-name").textContent = refreshed.student.full_name || refreshed.student.external_id;
        if ($("stu-id")) $("stu-id").textContent = refreshed.student.external_id || "—";
        if ($("stu-dept")) $("stu-dept").textContent = refreshed.student.department || "—";
        if ($("stu-year")) $("stu-year").textContent = refreshed.student.academic_year || "—";
        if ($("stu-sec")) $("stu-sec").textContent = refreshed.student.section || "—";
      }
      if (refreshed.erp) {
        if (state.erpPortalData) {
          state.erpPortalData.erp = refreshed.erp;
          const erpView = $("view-erp-portal");
          if (erpView && !erpView.classList.contains("hidden")) {
            renderErpModulePane(state.activeErpModule || "fee_payments");
          }
        }
        updateStudentSyncBadge(refreshed.erp);
      }
      if (!silent && refreshed.upstream_synced_sections && refreshed.upstream_synced_sections.length) {
        showToast(`✓ Live ERP updated: ${refreshed.upstream_synced_sections.join(", ")}`, "success");
      }
    } catch (_) {}
  }

  function updateStudentSyncBadge(erpObj) {
    const badge = $("stu-sync-badge");
    if (!badge || !erpObj) return;
    if (erpObj.live_synced_at) {
      badge.innerHTML = `<i class="status-dot green"></i> Live ERP Synced (${escapeHtml(formatUtc(erpObj.live_synced_at))})`;
    } else {
      badge.innerHTML = `<i class="status-dot yellow"></i> Click '⚡ Sync Live ERP' for Real-Time KLERP Data`;
    }
  }

  function buildLiveKlerpBookmarkletHref() {
    const origin = window.location.origin;
    const tid = state.selectedTenantId || (state.user && state.user.tenant_id) || "klu";
    const tok = state.token || "";
    const code = `(async()=>{if(!location.hostname.includes('kluniversity.in')){alert('Open https://newerp.kluniversity.in/ and log into ANY roll number first, then click this bookmark!');return;}const S=(h)=>String(h||'').replace(/<script[\\s\\S]*?<\\/script>/gi,' ').replace(/<style[\\s\\S]*?<\\/style>/gi,' ').replace(/<[^>]+>/g,' ').replace(/&nbsp;/gi,' ').replace(/\\s+/g,' ').trim();const F=async(r)=>(await fetch('/index.php?r='+r,{credentials:'include'})).text();const [hH,sH,pH,aH,fH]=await Promise.all([F('site%2Findexindi'),F('studentinfo%2Fstudentendexamresult%2Fsemendresult'),F('studentinfo%2Fstudentprofileinfo%2Fviewprofileindi'),F('studentattendance%2Fstudentdailyattendance%2Fsearchgetinput'),F('feepayments%2Fstudentfeeorderdetailsinfo%2Fmy_fee_orders')]);if(hH.toLowerCase().includes('loginform[username]')){alert('Please sign in on this KLERP page first, then click the bookmark again!');return;}const roll=(S(pH).match(/\\b(2\\d{9})\\b/)||S(sH).match(/\\b(2\\d{9})\\b/)||S(hH).match(/\\b(2\\d{9})\\b/)||[])[1]||'';const res=await fetch('${origin}/api/tenants/${tid}/erp/parse-sync',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer ${tok}'},body:JSON.stringify({raw_content:pH+'\\n'+sH+'\\n'+aH+'\\n'+fH})});const d=await res.json();if(res.ok){alert('✓ Synced Roll '+(roll||d.roll_no||'')+' to Campus AI ('+(d.synced_sections||[]).join(', ')+')! Switch back to your Campus AI tab.');}else{alert('Sync note: '+(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail)));}})();`;
    return "javascript:" + encodeURIComponent(code);
  }

  function openLiveSyncModal(bannerMsg = "", isWarn = false) {
    const modal = $("live-erp-sync-modal");
    if (!modal) return;
    const roll = (state.user && state.user.external_id) || ($("login-username") && $("login-username").value.trim()) || "your Roll No";
    $("modal-target-roll").textContent = roll;
    $("live-sync-modal-title").textContent = `Real-Time KLERP Sync — Roll No ${roll}`;
    const banner = $("live-sync-status-banner");
    if (bannerMsg) {
      banner.textContent = bannerMsg;
      banner.style.background = isWarn ? "#fffbeb" : "#f0fdf4";
      banner.style.borderColor = isWarn ? "#fde68a" : "#bbf7d0";
      banner.style.color = isWarn ? "#92400e" : "#166534";
    } else {
      banner.innerHTML = `Pull real-time Attendance, CGPA, Semester Grades, Profile &amp; Fees for Roll No <strong>${escapeHtml(roll)}</strong>.`;
      banner.style.background = "#f0fdf4";
      banner.style.borderColor = "#bbf7d0";
      banner.style.color = "#166534";
    }
    const bm = $("live-klerp-bookmarklet-link");
    if (bm) bm.href = buildLiveKlerpBookmarkletHref();
    modal.classList.remove("hidden");
  }

  function closeLiveSyncModal() {
    const modal = $("live-erp-sync-modal");
    if (modal) modal.classList.add("hidden");
  }

  function triggerLiveErpSyncForCurrentUser() {
    const roll = (state.user && state.user.external_id) || "";
    if (isKlerpExtActive()) {
      showToast(`Pulling real-time KLERP data for Roll No ${roll}…`, "info");
      window.postMessage({ type: "CAMPUS_AI_SYNC_ALL_KLERP", expectedRollNo: roll }, "*");
    } else {
      openLiveSyncModal();
    }
  }

  window.addEventListener("focus", () => {
    if (state.token && state.user && ["student", "faculty"].includes(state.user.role)) {
      if (isKlerpExtActive()) {
        window.postMessage({ type: "CAMPUS_AI_SYNC_ALL_KLERP", expectedRollNo: state.user.external_id || "" }, "*");
      }
      refreshActiveStudentViewsFromMongo(true);
    }
  });

  window.addEventListener("message", async (event) => {
    if (event.source !== window || !event.data) return;
    if (event.data.type === "CAMPUS_AI_EXT_READY") {
      klerpExtReady = true;
      syncSessionToExtension();
    } else if (event.data.type === "CAMPUS_AI_SYNC_COMPLETE") {
      const secs = (event.data.synced_sections || []).join(", ");
      showToast(`✓ Real-time KLERP synced (${secs || "all modules"})!`, "success");
      closeLiveSyncModal();
      await refreshActiveStudentViewsFromMongo(true);
    } else if (event.data.type === "CAMPUS_AI_SYNC_RESULT") {
      const s = event.data.sync || {};
      if (s.synced) {
        const secs = (s.sections || []).join(", ");
        showToast(`✓ Live KLERP data updated for Roll ${s.roll_no || ""} (${secs || "live"})!`, "success");
        closeLiveSyncModal();
        await refreshActiveStudentViewsFromMongo(true);
      } else if (s.roll_mismatch) {
        openLiveSyncModal(
          `Your KLERP tab is currently logged into Roll No ${s.klerp_roll_no}, while Campus AI is logged into ${s.expected_roll_no}. Click 'Switch / Sign In This Roll No on KLERP ↗' below to sign into ${s.expected_roll_no} and auto-sync!`,
          true
        );
      } else if (s.needs_klerp_login) {
        openLiveSyncModal(
          `KLERP session is not signed in yet for Roll No ${s.expected_roll_no || (state.user && state.user.external_id) || ""}. Click 'Switch / Sign In This Roll No on KLERP ↗' below—once you enter the KLERP CAPTCHA, your data will sync automatically!`,
          true
        );
      }
    } else if (event.data.type === "CAMPUS_AI_BRIDGE_LOGIN_RESULT" || event.data.type === "CAMPUS_AI_BRIDGE_LOGIN_DONE") {
      const r = event.data.result || (event.data.login ? { ok: true, login: event.data.login } : {});
      if (r.ok && r.login) {
        state.token = r.login.token;
        state.user = r.login.user;
        sessionStorage.setItem("campus_ai_token", r.login.token);
        updateSessionBar();
        showToast(
          `✓ Logged in as ${r.login.user.full_name} (${r.login.user.external_id}) with live KLERP data!`,
          "success"
        );
        await routeAuthenticatedUser();
      } else if (r.roll_mismatch) {
        showToast(
          `KLERP is currently logged in as ${r.klerp_roll_no} (you entered ${r.preferred_roll_no}). Switching KLERP login to ${r.preferred_roll_no}…`,
          "info"
        );
        window.postMessage({ type: "CAMPUS_AI_SWITCH_KLERP_ROLL", rollNo: r.preferred_roll_no }, "*");
      } else if (r.needs_klerp_login) {
        const roll = ($("login-username") && $("login-username").value.trim()) || "";
        showToast("Opening KLERP login — sign in with ANY roll number and it will sync back automatically!", "info");
        window.postMessage({ type: "CAMPUS_AI_SWITCH_KLERP_ROLL", rollNo: roll }, "*");
      } else if (r.error) {
        showToast(`KLERP Bridge error: ${r.error}`, "error");
      }
    }
  });
  try {
    window.postMessage({ type: "CAMPUS_AI_EXT_PING" }, "*");
  } catch (_) {}

  function isKlerpExtActive() {
    return klerpExtReady || document.documentElement.dataset.campusAiExt === "ready";
  }

  function openKlerpUrl(url, label = "KL ERP") {
    if (!url) return;
    const activeRoll = (state.user && state.user.external_id) || "";
    if (url.startsWith("https://newerp.kluniversity.in/") && isKlerpExtActive()) {
      window.postMessage({ type: "CAMPUS_AI_OPEN_ERP", url, rollNo: activeRoll, title: label }, "*");
      showToast(`Opening ${label} in KL ERP for ${activeRoll || "active session"}…`, "success");
      return true;
    }
    const rollHash = activeRoll && url.startsWith("https://newerp.kluniversity.in/")
      ? `#campus_ai_roll=${encodeURIComponent(activeRoll)}`
      : "";
    window.open(url + rollHash, "_blank", "noopener,noreferrer");
    return false;
  }

  // Intercept any direct newerp.kluniversity.in link when the Session Bridge extension is active
  document.addEventListener("click", (e) => {
    const anchor = e.target.closest && e.target.closest('a[href^="https://newerp.kluniversity.in/"]');
    if (!anchor) return;
    if (isKlerpExtActive()) {
      e.preventDefault();
      openKlerpUrl(anchor.href, anchor.textContent.replace("↗", "").trim() || "KL ERP");
    }
  });

  async function api(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (state.token) {
      headers["Authorization"] = `Bearer ${state.token}`;
    }
    const res = await fetch(path, Object.assign({}, options, { headers }));
    let payload = null;
    try {
      payload = await res.json();
    } catch (_) {
      payload = null;
    }
    if (!res.ok) {
      const detail = payload && payload.detail;
      const err = new Error(
        typeof detail === "string"
          ? detail
          : (detail && detail.message) || `Request failed (HTTP ${res.status})`
      );
      err.status = res.status;
      err.detail = detail;
      throw err;
    }
    return payload;
  }

  function switchView(name) {
    views.forEach((v) => {
      const node = $(`view-${v}`);
      if (node) {
        node.classList.toggle("hidden", v !== name);
      }
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function formatUtc(iso) {
    if (!iso) return "Never";
    try {
      const d = new Date(iso);
      return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    } catch (_) {
      return iso;
    }
  }

  function updateSessionBar() {
    const pill = $("session-pill");
    const adminBtn = $("btn-admin-portal");
    if (state.user && state.token) {
      pill.classList.remove("hidden");
      $("session-label").textContent = `${state.user.full_name} (${state.user.role.replace("_", " ")})`;
      adminBtn.classList.add("hidden");
    } else {
      pill.classList.add("hidden");
      adminBtn.classList.remove("hidden");
    }
  }

  // ======================== VIEW 1: LANDING & UNIVERSITY CARDS ========================
  async function loadLandingData() {
    try {
      const [info, uniRes] = await Promise.all([api("/api/info"), api("/api/universities")]);
      state.universities = uniRes.universities || [];
      $("stat-unis").textContent = String(state.universities.length);
      const totalDocs = state.universities.reduce((acc, u) => acc + (u.indexed_documents || 0), 0);
      $("stat-docs").textContent = `${totalDocs || info.documents}+`;
      renderUniversityCards(state.universities);
    } catch (err) {
      showToast(`Could not load university directory: ${err.message}`, "error");
    }
  }

  function renderUniversityCards(list) {
    const grid = $("uni-grid");
    grid.innerHTML = "";
    if (!list.length) {
      grid.innerHTML = `<div class="card"><p class="muted-note">No matching universities found.</p></div>`;
      return;
    }
    list.forEach((u) => {
      const card = document.createElement("article");
      card.className = "uni-card";

      const syncBadgeClass =
        u.sync_status === "GREEN" ? "badge-green" : u.sync_status === "YELLOW" ? "badge-amber" : "badge-red";
      const erpBadge = u.erp_available
        ? `<span class="badge badge-blue">ERP Available · ${escapeHtml(u.erp_name || "Connected")}</span>`
        : `<span class="badge badge-amber">Campus AI Managed Workspace</span>`;

      card.innerHTML = `
        <div class="uni-card-top">
          <div class="uni-crest" style="background: linear-gradient(135deg, ${escapeHtml(u.theme_secondary)}, ${escapeHtml(u.theme_primary)})">
            ${escapeHtml(u.logo_text || "UNI")}
          </div>
          <div>
            <h3>${escapeHtml(u.name)}</h3>
            <div class="uni-loc">${escapeHtml(u.location)}</div>
          </div>
        </div>
        <div class="uni-badges">
          ${erpBadge}
          <span class="badge ${syncBadgeClass}">KB: ${escapeHtml(u.sync_status || "GREEN")}</span>
        </div>
        <div class="uni-card-footer">
          <span class="uni-doc-stat">${u.indexed_documents || 0} verified records indexed</span>
          <button type="button" class="btn btn-primary btn-sm" data-access-tenant="${escapeHtml(u.tenant_id)}">
            Access Campus AI →
          </button>
        </div>
      `;
      grid.appendChild(card);
    });
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }

  // ======================== VIEW 2: KL ERP LOGIN & CAPTCHA CANVAS ========================
  function drawCaptchaCanvas(code) {
    const canvas = $("captcha-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // Subtle coral/pink hand-drawn look matching the uploaded KLERP screenshot
    ctx.save();
    ctx.font = "bold 28px 'Comic Sans MS', 'Trebuchet MS', cursive, sans-serif";
    ctx.textBaseline = "middle";
    const colors = ["#e34b66", "#d93b5c", "#eb5770", "#d44260"];
    for (let i = 0; i < code.length; i++) {
      const ch = code[i];
      const x = 14 + i * 22;
      const y = 24 + Math.sin(i * 1.4) * 3;
      const angle = ((i % 2 === 0 ? -1 : 1) * (4 + (i % 3) * 2) * Math.PI) / 180;
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(angle);
      ctx.fillStyle = colors[i % colors.length];
      ctx.shadowColor = "rgba(217, 59, 92, 0.25)";
      ctx.shadowBlur = 1;
      ctx.fillText(ch, 0, 0);
      ctx.restore();
    }
    ctx.restore();
  }

  async function refreshChallenge() {
    try {
      const ch = await api("/api/auth/challenge");
      state.challengeId = ch.challenge_id;
      drawCaptchaCanvas(ch.display_code);
      $("login-captcha").value = "";
    } catch (err) {
      showToast("Failed to load verification code", "error");
    }
  }

  async function openUniversityLogin(tenantId) {
    state.selectedTenantId = tenantId;
    $("login-error-box").classList.add("hidden");
    $("login-password").value = "";
    $("login-captcha").value = "";

    if (tenantId === "platform") {
      state.selectedUniversity = {
        tenant_id: "platform",
        name: "Campus AI Multi-University Control Plane",
        short_name: "Campus AI Admin",
        logo_text: "CAI",
        erp_name: "Control Plane",
        erp_url: "/",
        forgot_pwd_url: "/",
        parent_reg_url: "/",
        mfa_reg_url: "/",
      };
      $("login-uni-crest").textContent = "CAI";
      $("login-uni-name").textContent = "Campus AI Administrator Sign-In";
      $("login-uni-sub").textContent = "Enter Super Admin (super_admin) or Tenant Admin (klu_admin) credentials";
      $("login-official-erp-top").classList.add("hidden");
    } else {
      try {
        const u = await api(`/api/universities/${encodeURIComponent(tenantId)}`);
        state.selectedUniversity = u;
        $("login-uni-crest").textContent = u.logo_text || "UNI";
        $("login-uni-name").textContent = u.name;
        $("login-uni-sub").textContent = u.erp_available
          ? `Authorized Campus AI Gateway · Connected to ${u.erp_name}`
          : "Authorized Campus AI Institutional Gateway";
        const erpUrl = u.erp_url || u.website || "https://newerp.kluniversity.in/";
        $("login-official-erp-top").href = erpUrl;
        $("login-official-erp-top").classList.remove("hidden");
        $("link-forgot-pwd").href = u.forgot_pwd_url || erpUrl;
        $("link-parent-reg").href = u.parent_reg_url || erpUrl;
        $("link-mfa-reg").href = u.mfa_reg_url || erpUrl;
      } catch (err) {
        showToast(err.message, "error");
        return;
      }
    }

    state.authChannel = "authorized_directory";
    switchView("login");
    await refreshChallenge();
  }

  async function submitLogin(e) {
    e.preventDefault();
    const errBox = $("login-error-box");
    errBox.classList.add("hidden");

    const username = $("login-username").value.trim();
    const password = $("login-password").value;
    const verificationCode = $("login-captcha").value.trim();

    if (!username || !password || !verificationCode) {
      errBox.textContent = "Please enter your Username, Password, and the Verification Code.";
      errBox.classList.remove("hidden");
      return;
    }

    const submitBtn = $("btn-login-submit");
    const origText = submitBtn.textContent;
    submitBtn.disabled = true;
    submitBtn.textContent = "Logging in & Redirecting to AI Assistant…";
    try {
      let targetTenant = state.selectedTenantId;
      if (targetTenant === "platform" && username.endsWith("_admin") && username !== "super_admin") {
        targetTenant = username.replace(/_admin$/, "");
      }

      const res = await api(`/api/auth/${encodeURIComponent(targetTenant)}/login`, {
        method: "POST",
        body: JSON.stringify({
          username,
          password,
          challenge_id: state.challengeId,
          verification_code: verificationCode,
          auth_channel: "authorized_directory",
        }),
      });
      $("login-password").value = "";
      $("login-captcha").value = "";

      state.token = res.token;
      state.user = res.user;
      sessionStorage.setItem("campus_ai_token", res.token);
      updateSessionBar();
      showToast(`ERP Login verified — Welcome ${res.user.full_name}! Redirecting to AI Assistant…`, "success");
      await routeAuthenticatedUser();
    } catch (err) {
      $("login-password").value = "";
      errBox.textContent = err.message;
      errBox.classList.remove("hidden");
      await refreshChallenge();
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = origText;
    }
  }

  async function routeAuthenticatedUser() {
    if (!state.user) {
      switchView("landing");
      return;
    }
    if (state.user.role === "super_admin") {
      await openSuperAdminDashboard();
    } else if (state.user.role === "tenant_admin") {
      state.syncAdminTenantId = state.user.tenant_id;
      await openSyncAdminDashboard(state.user.tenant_id);
    } else {
      await openStudentDashboard(state.user.tenant_id);
    }
  }

  // ======================== VIEW 3: PERSONALIZED STUDENT DASHBOARD ========================
  async function openStudentDashboard(tenantId) {
    try {
      const [dash, histRes] = await Promise.all([
        api(`/api/tenants/${encodeURIComponent(tenantId)}/dashboard`),
        api(`/api/tenants/${encodeURIComponent(tenantId)}/chat/history`),
      ]);
      state.dashboardData = dash;
      state.selectedTenantId = tenantId;
      syncSessionToExtension();

      $("student-uni-pill").textContent = `${dash.university.name.toUpperCase()} · ISOLATED WORKSPACE`;
      $("student-welcome-title").textContent = dash.welcome_banner;

      const s = dash.student;
      const initials = (s.full_name || "ST")
        .split(" ")
        .map((p) => p[0])
        .join("")
        .slice(0, 2)
        .toUpperCase();
      $("stu-avatar").textContent = initials;
      $("stu-name").textContent = s.full_name || s.external_id;
      $("stu-role").textContent = s.role || "student";
      $("stu-id").textContent = s.external_id || "—";
      $("stu-dept").textContent = s.department || "—";
      $("stu-year").textContent = s.academic_year || "—";
      $("stu-sec").textContent = s.section || "—";
      $("stu-erp-link").textContent = `Built-in ${dash.university.erp_name || "ERP"} (SSO)`;

      const feesSvc = (dash.services || []).find((sv) => sv.id === "fees");
      const feesBtn = $("btn-goto-erp-fees");
      if (feesBtn && feesSvc && feesSvc.erp_url) {
        feesBtn.href = feesSvc.erp_url;
      }

      if (dash.erp_summary && dash.erp_summary.live_synced_at) {
        $("stu-sync-badge").innerHTML = `<i class="status-dot green"></i> Live ERP Synced (${escapeHtml(formatUtc(dash.erp_summary.live_synced_at))})`;
      } else {
        const dotColor =
          dash.sync_health.status_indicator === "GREEN"
            ? "green"
            : dash.sync_health.status_indicator === "YELLOW"
            ? "yellow"
            : "red";
        $("stu-sync-badge").innerHTML = `<i class="status-dot ${dotColor}"></i> ${dash.sync_health.indexed_documents} Verified Docs · Click '⚡ Sync Live ERP'`;
      }

      renderStudentServices(dash.services);
      selectStudentService(dash.services[0], false);
      renderDailyBriefing(dash.daily_briefing);

      // Populate isolated chat history
      const msgBox = $("student-messages");
      msgBox.innerHTML = "";
      state.chatHistory = [];
      const saved = histRes.history || [];
      if (!saved.length) {
        appendBotBubble({
          answer: `Hello ${s.full_name || ""}! ${dash.welcome_banner}. Click any service card on the left to jump straight to that ERP page (Fee Payments, Timetable, Attendance, Exams, Library, etc.) or ask a question below.`,
          intent: "greeting",
          provider: "campus-ai",
          latency_ms: 0,
          grounded: true,
          sources: [],
          erp_links: [],
        });
      } else {
        saved.forEach((turn) => {
          if (turn.role === "user") {
            appendUserBubble(turn.content);
            state.chatHistory.push({ role: "user", content: turn.content });
          } else {
            appendBotBubble({
              answer: turn.content,
              intent: turn.intent || "campus",
              provider: "history",
              latency_ms: turn.latency_ms || 0,
              grounded: Boolean(turn.grounded),
              sources: turn.sources || [],
              erp_links: turn.erp_links || [],
            });
            state.chatHistory.push({ role: "assistant", content: turn.content });
          }
        });
      }

      switchView("student");
      window.location.hash = "ai-assistant";
      setTimeout(() => {
        const chatIn = $("student-chat-input");
        if (chatIn) chatIn.focus();
      }, 150);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderStudentServices(services) {
    const grid = $("services-grid");
    grid.innerHTML = "";
    services.forEach((svc) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "service-tile";
      btn.dataset.serviceId = svc.id;
      const isDirectErp = svc.id !== "ai_assistant" && Boolean(svc.erp_url);
      btn.innerHTML = `
        <div class="service-tile-head">
          <strong>${escapeHtml(svc.title)}</strong>
          ${isDirectErp ? '<span class="service-erp-tag">ERP ↗</span>' : '<span class="service-erp-tag ai">AI</span>'}
        </div>
        <small>${escapeHtml(svc.description)}</small>
      `;
      btn.addEventListener("click", () => {
        selectStudentService(svc, true);
      });
      grid.appendChild(btn);
    });
  }

  const SERVICE_TO_ERP_MOD = {
    ai_assistant: "home",
    fees: "fee_payments",
    attendance: "attendance",
    examination: "exams",
    timetable: "timetable",
    library: "library",
    hostel: "hostel",
    placements: "placements",
    academics: "courses",
    student_services: "counselling",
  };

  function selectStudentService(svc, navigateToErp = false) {
    state.activeService = svc;
    document.querySelectorAll(".service-tile").forEach((el) => {
      el.classList.toggle("active", el.dataset.serviceId === svc.id);
    });
    $("active-service-title").textContent = svc.title;
    $("active-service-sub").textContent = svc.description;

    const targetMod = svc.erp_module_id || SERVICE_TO_ERP_MOD[svc.id] || "home";
    const directUrl = svc.erp_url || "https://newerp.kluniversity.in/index.php?r=site%2Findexindi";

    const erpBtn = $("active-service-erp-btn");
    erpBtn.textContent = `Open ${svc.erp_module} in ERP ↗`;
    erpBtn.href = directUrl;

    const ssoBtn = $("active-service-sso-btn");
    if (ssoBtn) {
      ssoBtn.onclick = () => openErpPortal(targetMod);
    }

    // Render direct official KLERP sub-page quick links for the selected service
    const qlBox = $("service-erp-links");
    if (qlBox) {
      qlBox.innerHTML = "";
      const qlinks = svc.erp_quick_links || [];
      if (qlinks.length) {
        qlBox.classList.remove("hidden");
        const lbl = document.createElement("span");
        lbl.className = "erp-ql-label";
        lbl.textContent = "Direct ERP Pages:";
        qlBox.appendChild(lbl);
        qlinks.forEach((lk) => {
          const a = document.createElement("a");
          a.className = "erp-ql-chip";
          a.href = lk.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = `${lk.label} ↗`;
          qlBox.appendChild(a);
        });
      } else {
        qlBox.classList.add("hidden");
      }
    }

    const promptsBox = $("service-prompts");
    promptsBox.innerHTML = "";
    const extraPrompt = svc.id === "fees" ? ["Open Fee Payments in ERP"] : [];
    extraPrompt.concat(svc.sample_prompts || []).forEach((p) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "prompt-chip";
      chip.textContent = p;
      chip.addEventListener("click", () => sendStudentQuestion(p));
      promptsBox.appendChild(chip);
    });

    // Navigate directly to the real ERP page when the user clicks an ERP service card
    if (navigateToErp && svc.id !== "ai_assistant" && directUrl) {
      openKlerpUrl(directUrl, svc.title);
    }
  }

  function appendUserBubble(text) {
    const box = $("student-messages");
    const div = document.createElement("div");
    div.className = "msg user";
    div.textContent = text;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  }

  function appendBotBubble(data) {
    const box = $("student-messages");
    const wrap = document.createElement("div");
    wrap.className = "msg bot" + (data.grounded === false ? " ungrounded" : "");

    const body = document.createElement("div");
    body.textContent = data.answer;
    wrap.appendChild(body);

    const linksRow = document.createElement("div");
    linksRow.className = "msg-links";
    const ssoMod = data.erp_redirect_module || "fee_payments";
    const ssoLabel = data.erp_redirect_label || "Fee Payments";

    if (data.erp_direct_url) {
      const directA = document.createElement("a");
      directA.className = "erp-action-pill primary";
      directA.href = data.erp_direct_url;
      directA.target = "_blank";
      directA.rel = "noopener noreferrer";
      directA.textContent = `Open KLERP → ${ssoLabel} ↗`;
      linksRow.appendChild(directA);
    }

    const ssoBtn = document.createElement("button");
    ssoBtn.type = "button";
    ssoBtn.className = "erp-action-pill";
    ssoBtn.style.cursor = "pointer";
    ssoBtn.textContent = `Built-in ERP → ${ssoLabel}`;
    ssoBtn.addEventListener("click", () => openErpPortal(ssoMod));
    linksRow.appendChild(ssoBtn);

    // Speak-aloud button (Multilingual TTS: EN / TE / HI)
    const speakBtn = document.createElement("button");
    speakBtn.type = "button";
    speakBtn.className = "erp-action-pill";
    speakBtn.style.cursor = "pointer";
    speakBtn.textContent = "🔊 Listen";
    speakBtn.addEventListener("click", () => speakTextAloud(data.answer, data.language || state.chatLanguage));
    linksRow.appendChild(speakBtn);

    // Agentic 1-Click Fee Payment Confirmation Card inside Chat!
    if (data.agentic_fee_proposal && data.agentic_fee_proposal.item_id) {
      const feeProp = data.agentic_fee_proposal;
      const payNowChatBtn = document.createElement("button");
      payNowChatBtn.type = "button";
      payNowChatBtn.className = "erp-action-pill primary";
      payNowChatBtn.style.cursor = "pointer";
      payNowChatBtn.style.background = "#0f766e";
      payNowChatBtn.textContent = `✓ Confirm & Pay ${formatInr(feeProp.due_inr)} Now`;
      payNowChatBtn.addEventListener("click", async () => {
        payNowChatBtn.disabled = true;
        payNowChatBtn.textContent = "Processing UPI Payment…";
        try {
          const tid = state.selectedTenantId || state.user.tenant_id;
          const res = await api(`/api/tenants/${encodeURIComponent(tid)}/erp/pay-fee`, {
            method: "POST",
            body: JSON.stringify({ item_id: feeProp.item_id, payment_method: "AI Agentic UPI Express" }),
          });
          payNowChatBtn.textContent = `✓ Paid (${res.receipt.receipt_no})`;
          showToast(`Payment completed! Receipt ${res.receipt.receipt_no} saved in MongoDB.`, "success");
          await refreshActiveStudentViewsFromMongo(true);
        } catch (err) {
          payNowChatBtn.disabled = false;
          payNowChatBtn.textContent = `Confirm & Pay ${formatInr(feeProp.due_inr)} Now`;
          showToast(err.message, "error");
        }
      });
      linksRow.appendChild(payNowChatBtn);
    }

    if (data.erp_links && data.erp_links.length) {
      data.erp_links.forEach((lk) => {
        if (data.erp_direct_url && lk.url === data.erp_direct_url) return;
        const a = document.createElement("a");
        a.className = "erp-action-pill";
        a.href = lk.url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = `${lk.label} ↗`;
        linksRow.appendChild(a);
      });
    }
    wrap.appendChild(linksRow);

    if (data.sources && data.sources.length) {
      const srcRow = document.createElement("div");
      srcRow.className = "msg-sources";
      srcRow.appendChild(document.createTextNode("Verified Sources: "));
      data.sources.forEach((s, idx) => {
        if (idx > 0) srcRow.appendChild(document.createTextNode(" · "));
        const a = document.createElement("a");
        a.href = s.url || "#";
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = s.description || s.id;
        srcRow.appendChild(a);
      });
      wrap.appendChild(srcRow);
    }

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    [
      `intent: ${data.intent || "general"}`,
      data.tenant_id ? `tenant: ${data.tenant_id}` : "",
      `${Math.round(data.latency_ms || 0)} ms`,
    ]
      .filter(Boolean)
      .forEach((label) => {
        const sp = document.createElement("span");
        sp.className = "msg-tag";
        sp.textContent = label;
        meta.appendChild(sp);
      });
    wrap.appendChild(meta);

    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
  }

  async function sendStudentQuestion(questionText) {
    const q = (questionText || "").trim();
    if (!q) return;
    const input = $("student-chat-input");
    const sendBtn = $("btn-student-send");
    input.value = "";
    sendBtn.disabled = true;
    appendUserBubble(q);

    try {
      const tid = state.selectedTenantId || state.user.tenant_id;
      const langSel = $("chat-lang-select");
      state.chatLanguage = (langSel && langSel.value) || state.chatLanguage || "en";
      const resp = await api(`/api/tenants/${encodeURIComponent(tid)}/chat`, {
        method: "POST",
        body: JSON.stringify({
          question: q,
          history: state.chatHistory.slice(-8),
          language: state.chatLanguage,
        }),
      });
      appendBotBubble(resp);
      if (state.autoSpeakTts) {
        speakTextAloud(resp.answer, resp.language || state.chatLanguage);
      }
      state.chatHistory.push({ role: "user", content: q }, { role: "assistant", content: resp.answer });

      // Automatic SSO redirect into ERP module when requested!
      if (resp.auto_redirect_erp && resp.erp_redirect_module) {
        showToast(`Redirecting via SSO to ERP → ${resp.erp_redirect_label || "Fee Payments"}…`, "info");
        setTimeout(() => openErpPortal(resp.erp_redirect_module), 650);
      }
    } catch (err) {
      appendBotBubble({
        answer: `Error: ${err.message}`,
        intent: "error",
        latency_ms: 0,
        grounded: false,
      });
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
  }

  // ======================== VIEW 3B: INTEGRATED SSO ERP PORTAL ========================
  async function openErpPortal(moduleId = "fee_payments") {
    const tid = state.selectedTenantId || (state.user && state.user.tenant_id) || "klu";
    try {
      const data = await api(`/api/tenants/${encodeURIComponent(tid)}/erp/portal?module=${encodeURIComponent(moduleId)}`);
      state.erpPortalData = data;
      state.activeErpModule = moduleId;

      const u = data.university || {};
      const e = data.erp || {};
      $("erp-portal-crest").textContent = u.logo_text || "ERP";
      $("erp-portal-uni-title").textContent = `${u.erp_name || "University ERP"} — Student Self-Service Portal`;
      $("erp-portal-sso-sub").textContent = `Logged in via Campus AI SSO · ${e.full_name} (${e.external_id})`;
      $("erp-portal-user-badge").textContent = `${e.external_id} · ${e.section || "Student"}`;
      const activeModObj = (data.modules || []).find((m) => m.id === moduleId);
      const extLink = $("erp-external-site-link");
      extLink.href = (activeModObj && activeModObj.erp_url) || data.active_module_url || u.erp_url || "https://newerp.kluniversity.in/index.php?r=site%2Findexindi";
      extLink.textContent = `Open ${(activeModObj && activeModObj.label) || "ERP"} on KLERP ↗`;

      renderErpSidebar(data.modules || [], moduleId);
      renderErpModulePane(moduleId);
      switchView("erp-portal");
      window.location.hash = `erp-${moduleId}`;
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function renderErpSidebar(modules, activeId) {
    const nav = $("erp-sidebar-menu");
    nav.innerHTML = "";
    modules.forEach((m) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "erp-nav-item" + (m.id === activeId ? " active" : "");
      btn.textContent = m.label;
      btn.addEventListener("click", () => {
        state.activeErpModule = m.id;
        renderErpSidebar(modules, m.id);
        renderErpModulePane(m.id);
        window.location.hash = `erp-${m.id}`;
      });
      nav.appendChild(btn);
    });
  }

  function bindPaneLiveSyncButtons(pane) {
    if (!pane) return;
    pane.querySelectorAll("[data-trigger-live-sync]").forEach((btn) => {
      btn.addEventListener("click", () => openLiveSyncModal());
    });
  }

  function formatInr(amount) {
    return "Rs " + Number(amount || 0).toLocaleString("en-IN");
  }

  function renderErpModulePane(modId) {
    const pane = $("erp-module-content");
    const e = (state.erpPortalData && state.erpPortalData.erp) || {};
    const mods = (state.erpPortalData && state.erpPortalData.modules) || [];
    const modObj = mods.find((x) => x.id === modId) || { label: "Fee Payments", erp_url: "https://newerp.kluniversity.in/index.php?r=site%2Findexindi", quick_links: [] };
    const title = modObj.label;

    const extLink = $("erp-external-site-link");
    if (extLink && modObj.erp_url) {
      extLink.href = modObj.erp_url;
      extLink.textContent = `Open ${title} on KLERP ↗`;
    }

    const qlinks = modObj.quick_links || [];
    const quickLinksHtml = qlinks.length
      ? `
        <div class="erp-direct-bar">
          <span class="erp-direct-label">Official KLERP Direct Pages:</span>
          ${qlinks
            .map(
              (lk) =>
                `<a class="erp-direct-link" href="${escapeHtml(lk.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(lk.label)} ↗</a>`
            )
            .join("")}
        </div>
      `
      : "";

    const syncPillText = e.live_synced_at
      ? `✓ Live KLERP Synced (${formatUtc(e.live_synced_at)})`
      : "⚡ Awaiting Live KLERP Sync for This Roll No";
    const headerHtml = `
      <div class="erp-pane-head">
        <div>
          <h2>${escapeHtml(title)}</h2>
          <small style="color:#64748b">${escapeHtml(e.full_name)} · Roll No: <strong>${escapeHtml(e.external_id)}</strong> · ${escapeHtml(e.department)} · Section ${escapeHtml(e.section || "—")}</small>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <button type="button" class="erp-pay-btn" data-trigger-live-sync="1" style="background:#0f766e">
            ⚡ Sync Live from KLERP
          </button>
          <a class="erp-pay-btn" href="${escapeHtml(modObj.erp_url || "https://newerp.kluniversity.in/")}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">
            Open Live KLERP Page ↗
          </a>
          <span class="erp-sso-pill">${escapeHtml(syncPillText)}</span>
        </div>
      </div>
      ${quickLinksHtml}
    `;

    if (modId === "fee_payments") {
      const items = e.fee_items || [];
      const txns = e.transactions || [];
      const totalPaid = items.reduce((s, i) => s + Number(i.paid_inr || 0), 0);
      const pendingCompulsory = items
        .filter((i) => i.status === "PENDING")
        .reduce((s, i) => s + Number(i.due_inr || 0), 0);

      pane.innerHTML = `
        ${headerHtml}
        <div class="erp-kpi-row">
          <div class="erp-kpi"><span>Student Roll No</span><strong>${escapeHtml(e.external_id)}</strong></div>
          <div class="erp-kpi"><span>Total Paid (2026-27)</span><strong style="color:#16a34a">${formatInr(totalPaid)}</strong></div>
          <div class="erp-kpi"><span>Compulsory Pending Dues</span><strong style="color:${pendingCompulsory > 0 ? "#d97706" : "#16a34a"}">${formatInr(pendingCompulsory)}</strong></div>
          <div class="erp-kpi"><span>Academic Year</span><strong>${escapeHtml(e.academic_year)}</strong></div>
        </div>
        <h3 style="color:#0b3d6b;margin:0 0 10px">Online Fee Payment Schedule</h3>
        <div class="table-wrap">
          <table class="erp-table">
            <thead>
              <tr>
                <th>Fee Particular</th>
                <th>Payee</th>
                <th>Total Fee</th>
                <th>Paid</th>
                <th>Balance Due</th>
                <th>Due Date</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              ${items
                .map(
                  (it) => `
                <tr>
                  <td><strong>${escapeHtml(it.category)}</strong></td>
                  <td>${escapeHtml(it.payee)}</td>
                  <td>${formatInr(it.amount_inr)}</td>
                  <td>${formatInr(it.paid_inr)}</td>
                  <td><strong>${formatInr(it.due_inr)}</strong></td>
                  <td>${escapeHtml(it.due_date)}</td>
                  <td><span class="${it.status === "PAID" ? "erp-status-paid" : "erp-status-pending"}">${escapeHtml(it.status)}</span></td>
                  <td>
                    ${
                      it.status === "PAID"
                        ? '<span style="color:#16a34a;font-weight:700">✓ Receipt Saved</span>'
                        : `<button type="button" class="erp-pay-btn" data-pay-item="${escapeHtml(it.item_id)}">Pay Now</button>`
                    }
                  </td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>

        <h3 style="color:#0b3d6b;margin:26px 0 10px">Verified Fee Receipts (Stored in MongoDB)</h3>
        <div class="table-wrap">
          <table class="erp-table">
            <thead>
              <tr><th>Receipt No</th><th>Description</th><th>Amount</th><th>Mode</th><th>Timestamp</th><th>Status</th></tr>
            </thead>
            <tbody>
              ${txns
                .map(
                  (t) => `
                <tr>
                  <td><code>${escapeHtml(t.receipt_no)}</code></td>
                  <td>${escapeHtml(t.description)}</td>
                  <td><strong>${formatInr(t.amount_inr)}</strong></td>
                  <td>${escapeHtml(t.payment_method)}</td>
                  <td>${escapeHtml(formatUtc(t.paid_at))}</td>
                  <td><span class="erp-status-paid">${escapeHtml(t.status)}</span></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;

      pane.querySelectorAll("[data-pay-item]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const itemId = btn.dataset.payItem;
          btn.disabled = true;
          btn.textContent = "Processing…";
          try {
            const tid = state.selectedTenantId || state.user.tenant_id;
            const res = await api(`/api/tenants/${encodeURIComponent(tid)}/erp/pay-fee`, {
              method: "POST",
              body: JSON.stringify({ item_id: itemId, payment_method: "UPI / ERP Online Gateway" }),
            });
            state.erpPortalData.erp = res.erp;
            renderErpModulePane("fee_payments");
            showToast(`Payment successful! Receipt ${res.receipt.receipt_no} saved to MongoDB.`, "success");
          } catch (err) {
            showToast(err.message, "error");
            btn.disabled = false;
            btn.textContent = "Pay Now";
          }
        });
      });
      bindPaneLiveSyncButtons(pane);
      return;
    }

    if (modId === "attendance") {
      const rows = e.attendance || [];
      const meta = e.attendance_meta || {};
      const isLive = meta.source === "klerp_live" || meta.source === "verified_seed";
      const statusHtml = isLive
        ? `<span class="erp-status-paid">✓ Synced Attendance for Roll ${escapeHtml(e.external_id)} (${escapeHtml(meta.academic_year || "")} · ${escapeHtml(meta.semester || "")})</span>`
        : `<span class="erp-status-pending">Awaiting Live KLERP Attendance for Roll ${escapeHtml(e.external_id)} — Click '⚡ Sync Live from KLERP' above</span>`;
      pane.innerHTML = `
        ${headerHtml}
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin:0 0 12px">
          <div>${statusHtml}</div>
          <button type="button" class="erp-pay-btn" id="btn-refresh-live-erp" style="background:#0f766e">↻ Refresh MongoDB State</button>
        </div>
        <p style="color:#475569;margin-top:0">Minimum <strong>75%</strong> attendance in each course is mandatory for End-Semester Exam eligibility.</p>
        <div class="table-wrap">
          <table class="erp-table">
            <thead><tr><th>Course Code</th><th>Course Title</th><th>Attended</th><th>Conducted</th><th>Percentage</th><th>Att. Marks</th><th>Eligibility</th></tr></thead>
            <tbody>
              ${rows
                .map(
                  (r) => `
                <tr>
                  <td><code>${escapeHtml(r.code)}</code></td>
                  <td><strong>${escapeHtml(r.course)}</strong></td>
                  <td>${r.conducted > 0 ? r.attended : "—"}</td>
                  <td>${r.conducted > 0 ? r.conducted : "—"}</td>
                  <td><strong>${r.conducted > 0 ? r.pct + "%" : "Pending Sync"}</strong></td>
                  <td>${r.conducted > 0 ? r.marks + " / 5" : "—"}</td>
                  <td><span class="${r.conducted > 0 && r.pct >= 75 ? "erp-status-paid" : "erp-status-pending"}">${escapeHtml(r.status)}</span></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      bindPaneLiveSyncButtons(pane);
      const refBtn = $("btn-refresh-live-erp");
      if (refBtn) refBtn.onclick = () => refreshActiveStudentViewsFromMongo(false);
      return;
    }

    if (modId === "hallticket" || modId === "exams") {
      const exams = e.exams || [];
      const results = e.exam_results || [];
      const summary = e.result_summary || {};
      const awaiting = summary.awaiting_courses || [];
      const cgpaLabel = e.cgpa != null ? `CGPA: ${e.cgpa}` : "CGPA: Not Synced Yet";
      const creditsLabel =
        summary.declared_credits != null
          ? `Declared Credits: ${summary.declared_credits} / ${summary.registered_credits ?? "—"}`
          : "Click '⚡ Sync Live from KLERP' to pull Semester Results";
      pane.innerHTML = `
        ${headerHtml}
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin:0 0 14px">
          <span class="${e.cgpa != null ? "erp-status-paid" : "erp-status-pending"}">${escapeHtml(cgpaLabel)} · ${escapeHtml(creditsLabel)}</span>
          <button type="button" class="erp-pay-btn" id="btn-refresh-live-exams" style="background:#0f766e">↻ Refresh Synced Results</button>
        </div>
        ${
          results.length
            ? `
          <h3 style="color:#0b3d6b;margin:0 0 10px">Sem End Exam Results — Roll No ${escapeHtml(e.external_id)}</h3>
          ${
            awaiting.length
              ? `<p style="color:#6d28d9;font-size:12.5px;margin:0 0 10px"><strong>Result Not Yet Declared (${summary.awaiting_credits ?? awaiting.length} Credits):</strong> ${escapeHtml(awaiting.join(", "))}</p>`
              : ""
          }
          <div class="table-wrap" style="margin-bottom:22px">
            <table class="erp-table">
              <thead><tr><th>Code</th><th>Course Name</th><th>Grade</th><th>GP</th><th>Credits</th><th>Year</th><th>Sem</th></tr></thead>
              <tbody>
                ${results
                  .map(
                    (r) => `
                  <tr>
                    <td><code>${escapeHtml(r.code)}</code></td>
                    <td><strong>${escapeHtml(r.course)}</strong></td>
                    <td><span class="erp-status-paid">${escapeHtml(r.grade)}</span></td>
                    <td>${r.grade_point}</td>
                    <td>${r.credits}</td>
                    <td>${escapeHtml(r.academic_year || "")}</td>
                    <td>${escapeHtml(r.semester || "")}</td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        `
            : `<div style="background:#f8fafc;border:1px dashed #94a3b8;border-radius:10px;padding:16px;margin-bottom:18px;color:#334155;font-size:13.5px">
                 No semester exam results have been pulled yet for Roll No <strong>${escapeHtml(e.external_id)}</strong>. Click <strong>⚡ Sync Live from KLERP</strong> above to fetch this roll number's real KLERP grades in real time.
               </div>`
        }
        <div class="erp-hallticket-box">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px">
            <strong style="color:#0b3d6b;font-size:17px">OFFICIAL EXAMINATION HALL TICKET — A.Y. 2026-27</strong>
            <span class="erp-status-paid">ROLL NO: ${escapeHtml(e.external_id)}</span>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;font-size:13.5px">
            <div><strong>Candidate Name:</strong> ${escapeHtml(e.full_name)}</div>
            <div><strong>Hall Ticket / ID:</strong> ${escapeHtml(e.external_id)}</div>
            <div><strong>Programme:</strong> ${escapeHtml(e.department)}</div>
            <div><strong>Section:</strong> ${escapeHtml(e.section)}</div>
          </div>
        </div>
        <div class="table-wrap">
          <table class="erp-table">
            <thead><tr><th>Exam Type</th><th>Course</th><th>Date &amp; Session</th><th>Room / Hall</th><th>Status / Marks</th></tr></thead>
            <tbody>
              ${exams
                .map(
                  (ex) => `
                <tr>
                  <td><strong>${escapeHtml(ex.exam)}</strong></td>
                  <td>${escapeHtml(ex.course)}</td>
                  <td>${escapeHtml(ex.date)}</td>
                  <td>${escapeHtml(ex.hall)}</td>
                  <td><span class="erp-status-paid">${escapeHtml(ex.status)}</span></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      bindPaneLiveSyncButtons(pane);
      const refEx = $("btn-refresh-live-exams");
      if (refEx) refEx.onclick = () => refreshActiveStudentViewsFromMongo(false);
      return;
    }

    if (modId === "timetable") {
      const tt = e.timetable || [];
      pane.innerHTML = `
        ${headerHtml}
        <div class="table-wrap">
          <table class="erp-table">
            <thead><tr><th>Day</th><th>Morning Slot 1</th><th>Forenoon Slot 2</th><th>Afternoon Lab / Activity</th></tr></thead>
            <tbody>
              ${tt
                .map(
                  (d) => `
                <tr>
                  <td><strong>${escapeHtml(d.day)}</strong></td>
                  <td>${escapeHtml(d.slot1)}</td>
                  <td>${escapeHtml(d.slot2)}</td>
                  <td>${escapeHtml(d.slot3)}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      bindPaneLiveSyncButtons(pane);
      return;
    }

    if (modId === "cgpa") {
      const sems = e.sgpa_history || [];
      const summary = e.result_summary || {};
      const results = e.exam_results || [];
      pane.innerHTML = `
        ${headerHtml}
        <div class="erp-kpi-row">
          <div class="erp-kpi"><span>Cumulative CGPA</span><strong style="color:#0e76bc">${e.cgpa != null ? escapeHtml(String(e.cgpa)) : "Sync KLERP"}</strong></div>
          <div class="erp-kpi"><span>Registered Credits</span><strong>${summary.registered_credits != null ? escapeHtml(String(summary.registered_credits)) : "—"}</strong></div>
          <div class="erp-kpi"><span>Obtained Credits</span><strong style="color:#16a34a">${summary.obtained_credits != null ? escapeHtml(String(summary.obtained_credits)) : "—"}</strong></div>
          <div class="erp-kpi"><span>Awaiting Result Credits</span><strong style="color:#d97706">${summary.awaiting_credits != null ? escapeHtml(String(summary.awaiting_credits)) : "—"}</strong></div>
        </div>
        ${
          sems.length
            ? `
          <h3 style="color:#0b3d6b;margin:0 0 10px">Semester-Wise SGPA Summary — Roll No ${escapeHtml(e.external_id)}</h3>
          <table class="erp-table" style="margin-bottom:22px">
            <thead><tr><th>Semester</th><th>SGPA</th><th>Credits Earned</th><th>Backlogs</th></tr></thead>
            <tbody>
              ${sems
                .map(
                  (s) => `<tr><td><strong>${escapeHtml(s.semester)}</strong></td><td><strong>${s.sgpa}</strong></td><td>${s.credits}</td><td>${s.backlogs}</td></tr>`
                )
                .join("")}
            </tbody>
          </table>
        `
            : `<div style="background:#f8fafc;border:1px dashed #94a3b8;border-radius:10px;padding:16px;margin-bottom:18px;color:#334155;font-size:13.5px">
                 No live CGPA / SGPA record synced yet for Roll No <strong>${escapeHtml(e.external_id)}</strong>. Click <strong>⚡ Sync Live from KLERP</strong> above to fetch this roll number's real CGPA &amp; course grades in real time!
               </div>`
        }
        ${
          results.length
            ? `
          <h3 style="color:#0b3d6b;margin:0 0 10px">Declared Course Grades (${results.length} Courses)</h3>
          <div class="table-wrap">
            <table class="erp-table">
              <thead><tr><th>Course Code</th><th>Course Name</th><th>Grade</th><th>Grade Point</th><th>Credits</th><th>Term</th></tr></thead>
              <tbody>
                ${results
                  .map(
                    (r) => `<tr><td><code>${escapeHtml(r.code)}</code></td><td><strong>${escapeHtml(r.course)}</strong></td><td><span class="erp-status-paid">${escapeHtml(r.grade)}</span></td><td>${r.grade_point}</td><td>${r.credits}</td><td>${escapeHtml(r.academic_year || "")} ${escapeHtml(r.semester || "")}</td></tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        `
            : ""
        }
      `;
      bindPaneLiveSyncButtons(pane);
      return;
    }

    // Home, Courses, Hostel, Library, Counselling overview cards
    const lib = e.library || {};
    const hst = e.hostel || {};
    pane.innerHTML = `
      ${headerHtml}
      <div class="erp-kpi-row">
        <div class="erp-kpi"><span>Assigned Counsellor</span><strong style="font-size:15px">${escapeHtml(e.counsellor || "Academic Mentor")}</strong></div>
        <div class="erp-kpi"><span>Library Books Issued</span><strong>${(lib.currently_issued || []).length} / ${lib.borrow_limit || 4}</strong></div>
        <div class="erp-kpi"><span>Library Overdue Fine</span><strong style="color:#16a34a">${formatInr(lib.fine_due_inr || 0)}</strong></div>
        <div class="erp-kpi"><span>Hostel Wi-Fi Window</span><strong style="font-size:13px">${escapeHtml(hst.wifi_policy || "Active")}</strong></div>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">
        <button type="button" class="erp-pay-btn" id="erp-quick-fees">Go to Fee Payments →</button>
        <button type="button" class="erp-pay-btn" style="background:#0f766e" id="erp-quick-att">View Attendance Register →</button>
        <button type="button" class="erp-pay-btn" style="background:#4338ca" id="erp-quick-ht">Download Hall Ticket →</button>
      </div>
    `;
    bindPaneLiveSyncButtons(pane);
    const qf = $("erp-quick-fees");
    if (qf) qf.onclick = () => openErpPortal("fee_payments");
    const qa = $("erp-quick-att");
    if (qa) qa.onclick = () => openErpPortal("attendance");
    const qh = $("erp-quick-ht");
    if (qh) qh.onclick = () => openErpPortal("hallticket");
  }

  // ======================== VIEW 4: INSTITUTION REGISTRATION ========================
  function toggleHasErpFields(hasErp) {
    $("card-erp-yes").classList.toggle("selected", hasErp);
    $("card-erp-no").classList.toggle("selected", !hasErp);
    $("erp-yes-fields").classList.toggle("hidden", !hasErp);
    $("erp-no-fields").classList.toggle("hidden", hasErp);
    $("input-erp-name").required = hasErp;
  }

  async function submitInstitutionRegistration(e) {
    e.preventDefault();
    const form = e.target;
    const fd = new FormData(form);
    const hasErp = fd.get("has_erp") === "yes";
    const payload = {
      institution_name: fd.get("institution_name"),
      institution_type: fd.get("institution_type"),
      official_email: fd.get("official_email"),
      contact_person: fd.get("contact_person"),
      phone_number: fd.get("phone_number"),
      website: fd.get("website"),
      country: fd.get("country"),
      state: fd.get("state"),
      city: fd.get("city"),
      has_erp: hasErp,
      erp_name: hasErp ? fd.get("erp_name") || "" : "",
      erp_provider: hasErp ? fd.get("erp_provider") || "" : "",
      erp_website: hasErp ? fd.get("erp_website") || "" : "",
      api_availability: hasErp ? fd.get("api_availability") || "" : "",
      integration_docs: hasErp ? fd.get("integration_docs") || "" : "",
      export_formats: hasErp ? fd.get("export_formats") || "" : "",
      requirements_notes: !hasErp ? fd.get("requirements_notes") || "" : "",
    };

    const btn = $("btn-submit-registration");
    btn.disabled = true;
    try {
      const res = await api("/api/institutions/register", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const box = $("reg-success-card");
      box.innerHTML = `
        <strong>Registration Request Submitted — Reference: <code>${escapeHtml(res.reference_code)}</code></strong>
        <p style="margin:8px 0 0;color:#cbd5e1;font-size:14px">${escapeHtml(res.message)}</p>
      `;
      box.classList.remove("hidden");
      form.reset();
      toggleHasErpFields(true);
      showToast(`Submitted request ${res.reference_code}`, "success");
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  // ======================== VIEW 5: ERP SYNCHRONIZATION DASHBOARD ========================
  function setPipelineVisualState(mode) {
    const pills = document.querySelectorAll("#sync-stages-bar .stage-pill");
    pills.forEach((p) => {
      p.classList.remove("done", "running", "failed");
      if (mode === "running") p.classList.add("running");
      else if (mode === "failed") p.classList.add("failed");
      else p.classList.add("done");
    });
  }

  async function openSyncAdminDashboard(tenantId) {
    state.syncAdminTenantId = tenantId;
    const superBackBtn = $("btn-switch-to-superadmin");
    const selector = $("sync-tenant-selector");

    if (state.user && state.user.role === "super_admin") {
      superBackBtn.style.display = "inline-flex";
      const ov = await api("/api/superadmin/overview");
      selector.innerHTML = "";
      (ov.institutions || []).forEach((inst) => {
        const opt = document.createElement("option");
        opt.value = inst.tenant_id;
        opt.textContent = `${inst.name} (${inst.tenant_id})`;
        opt.selected = inst.tenant_id === tenantId;
        selector.appendChild(opt);
      });
      selector.classList.remove("hidden");
    } else {
      superBackBtn.style.display = "none";
      selector.classList.add("hidden");
    }

    await refreshSyncDashboardData();
    switchView("sync-admin");
  }

  async function refreshSyncDashboardData() {
    const tid = state.syncAdminTenantId;
    const data = await api(`/api/admin/tenants/${encodeURIComponent(tid)}/sync/status`);
    const c = data.connector || {};
    const t = data.tenant || {};

    $("sync-dash-title").textContent = `${t.short_name || t.name} — ERP Synchronization Dashboard`;

    // Status Indicator (GREEN / YELLOW / RED)
    const ind = c.status_indicator || "GREEN";
    const beaconDot = $("sync-status-beacon").querySelector(".beacon-dot");
    beaconDot.className = `beacon-dot ${ind.toLowerCase()}`;
    const indText =
      ind === "GREEN"
        ? "GREEN · Successfully Synchronized"
        : ind === "YELLOW"
        ? "YELLOW · Synchronization in Progress"
        : "RED · Synchronization Failed";
    $("sync-status-label").textContent = indText;
    setPipelineVisualState(ind === "YELLOW" ? "running" : ind === "RED" ? "failed" : "done");

    const warnBanner = $("sync-warning-banner");
    if (ind === "RED" || c.last_error) {
      warnBanner.textContent = c.kb_status_message || c.last_error;
      warnBanner.classList.remove("hidden");
    } else {
      warnBanner.classList.add("hidden");
    }

    $("m-erp-name").textContent = c.erp_name || t.erp_name || "Dataset Connector";
    $("m-connector-type").textContent = `Mode: ${c.connector_type || "scheduled_export"}`;
    $("m-last-sync").textContent = formatUtc(c.last_success_at);
    $("m-kb-status").textContent = (c.kb_status_message || "Verified").slice(0, 60);
    $("m-next-sync").textContent = c.schedule_interval === "manual" ? "Manual Only" : formatUtc(c.next_run_at);
    $("m-schedule-label").textContent = `Interval: ${c.schedule_interval || "6h"}`;
    $("m-doc-count").textContent = String(c.indexed_documents || 0);
    $("m-added").textContent = `+${c.last_added || 0}`;
    $("m-updated").textContent = `~${c.last_updated || 0}`;
    $("m-failed").textContent = String(c.failed_attempts || 0);
    $("m-health-short").textContent = ind === "GREEN" ? "Active & Verified" : ind === "YELLOW" ? "Syncing…" : "Serving Last Snapshot";
    $("m-webhook-url").textContent = `POST ${data.webhook_endpoint}`;

    // Populate schedule form
    $("cfg-schedule").value = c.schedule_interval || "6h";
    $("cfg-connector-type").value = c.connector_type || "scheduled_export";
    $("cfg-erp-name").value = c.erp_name || t.erp_name || "";
    $("cfg-endpoint-url").value = c.endpoint_url || "";
    $("cfg-auth-env").value = c.auth_env_var || "";
    $("cfg-db-env").value = c.db_dsn_env_var || "";

    // Render sync history rows
    const tbody = $("sync-history-tbody");
    tbody.innerHTML = "";
    (data.history || []).forEach((r) => {
      const tr = document.createElement("tr");
      const badgeCls = r.status === "success" ? "badge-green" : r.status === "running" ? "badge-amber" : "badge-red";
      tr.innerHTML = `
        <td>#${r.id}</td>
        <td>${escapeHtml(formatUtc(r.started_at))}</td>
        <td>${escapeHtml(r.trigger_type)}</td>
        <td>${escapeHtml(r.connector_type)}</td>
        <td><span class="badge ${badgeCls}">${escapeHtml(r.status)}</span></td>
        <td>${r.total_indexed}</td>
        <td class="text-green">+${r.added_count}</td>
        <td class="text-amber">~${r.updated_count}</td>
        <td class="text-red">-${r.deleted_count}</td>
        <td>${r.unchanged_count}</td>
        <td>${escapeHtml(r.warning_message || r.error_message || "OK")}</td>
      `;
      tbody.appendChild(tr);
    });
    await refreshAdminAiIntelligence(state.syncAdminTenantId || "klu");
  }

  async function runSyncAction(rebuild = false) {
    const tid = state.syncAdminTenantId;
    setPipelineVisualState("running");
    $("sync-status-label").textContent = "YELLOW · Synchronization in Progress";
    try {
      const res = await api(`/api/admin/tenants/${encodeURIComponent(tid)}/sync/run`, {
        method: "POST",
        body: JSON.stringify({ rebuild }),
      });
      await refreshSyncDashboardData();
      if (res.status === "success") {
        showToast(
          `${rebuild ? "Rebuilt KB" : "Synchronized"}: ${res.total_indexed} docs (+${res.added} new, ~${res.updated} updated, -${res.deleted} removed)`,
          "success"
        );
      } else {
        showToast(res.warning || "Synchronization failed — last snapshot retained", "error");
      }
    } catch (err) {
      await refreshSyncDashboardData();
      showToast(err.message, "error");
    }
  }

  async function submitDatasetUpload(e) {
    e.preventDefault();
    const tid = state.syncAdminTenantId;
    const filename = $("dataset-filename").value.trim() || "erp_delta_update.csv";
    const content = $("dataset-content-area").value;
    const snapshotMode = $("dataset-snapshot-mode").checked;

    if (!content.trim()) {
      showToast("Please select a file or paste updated CSV/JSON records first.", "error");
      return;
    }

    setPipelineVisualState("running");
    const btn = $("btn-run-upload-sync");
    btn.disabled = true;
    try {
      const res = await api(`/api/admin/tenants/${encodeURIComponent(tid)}/sync/upload`, {
        method: "POST",
        body: JSON.stringify({ filename, content, snapshot_mode: snapshotMode }),
      });
      await refreshSyncDashboardData();
      showToast(
        `Incremental sync complete: +${res.added} added, ~${res.updated} modified, -${res.deleted} deleted (${res.unchanged} unchanged skipped)`,
        "success"
      );
    } catch (err) {
      await refreshSyncDashboardData();
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  async function saveScheduleConfig(e) {
    e.preventDefault();
    const tid = state.syncAdminTenantId;
    try {
      await api(`/api/admin/tenants/${encodeURIComponent(tid)}/sync/schedule`, {
        method: "POST",
        body: JSON.stringify({
          schedule_interval: $("cfg-schedule").value,
          connector_type: $("cfg-connector-type").value,
          erp_name: $("cfg-erp-name").value.trim(),
          endpoint_url: $("cfg-endpoint-url").value.trim(),
          auth_env_var: $("cfg-auth-env").value.trim(),
          db_dsn_env_var: $("cfg-db-env").value.trim(),
          export_path: "",
          db_query: "",
          webhook_enabled: true,
        }),
      });
      await refreshSyncDashboardData();
      showToast("Synchronization schedule & connector settings updated.", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ======================== VIEW 6: SUPER ADMIN DASHBOARD ========================
  async function openSuperAdminDashboard() {
    await refreshSuperAdminData();
    switchView("superadmin");
  }

  async function refreshSuperAdminData() {
    const data = await api("/api/superadmin/overview");
    const m = data.metrics || {};

    $("sa-total-tenants").textContent = String(m.tenants_total || 0);
    $("sa-active-tenants").textContent = String(m.tenants_active || 0);
    $("sa-pending-reqs").textContent = String(m.pending_registrations || 0);
    $("sa-total-docs").textContent = String(m.total_indexed_documents || 0);
    $("sa-total-queries").textContent = String(m.total_queries || 0);
    $("sa-errors").textContent = String(m.integration_errors || 0);

    const dbInfo = data.database || {};
    if (dbInfo.backend) {
      $("sa-db-summary").textContent =
        `Backend: ${dbInfo.backend} (${dbInfo.engine_mode}) · DB: ${dbInfo.database_name} · S3 Backup: ${dbInfo.s3_backup_uri || "Local WAL + Atomic Snapshot Active"}`;
      const countsBox = $("sa-db-counts");
      countsBox.innerHTML = "";
      Object.entries(dbInfo.collection_counts || {}).forEach(([col, num]) => {
        const sp = document.createElement("span");
        sp.className = "badge badge-blue";
        sp.textContent = `${col}: ${num}`;
        countsBox.appendChild(sp);
      });
    }

    const reqs = data.registration_requests || [];
    $("sa-req-count-badge").textContent = `${reqs.length} Total (${m.pending_registrations || 0} Pending)`;
    const reqBody = $("sa-requests-tbody");
    reqBody.innerHTML = "";
    if (!reqs.length) {
      reqBody.innerHTML = `<tr><td colspan="7" class="muted-note">No institution registration requests submitted yet.</td></tr>`;
    } else {
      reqs.forEach((r) => {
        const tr = document.createElement("tr");
        const stBadge =
          r.status === "approved" ? "badge-green" : r.status === "rejected" ? "badge-red" : "badge-amber";
        const erpSummary = r.has_erp
          ? `Yes · ${escapeHtml(r.erp_name || "ERP")} (${escapeHtml(r.api_availability || "Export")})`
          : `No · AI-ERP Onboarding Request`;
        const actions =
          r.status === "pending"
            ? `<div class="table-actions">
                 <button type="button" class="btn btn-primary btn-xs" data-approve-req="${r.id}">Approve &amp; Provision</button>
                 <button type="button" class="btn btn-danger-outline btn-xs" data-reject-req="${r.id}">Reject</button>
               </div>`
            : `<small class="muted-note">${r.provisioned_tenant ? `tenant: ${escapeHtml(r.provisioned_tenant)}` : escapeHtml(r.reviewed_by || "Reviewed")}</small>`;
        tr.innerHTML = `
          <td><code>${escapeHtml(r.reference_code)}</code></td>
          <td><strong>${escapeHtml(r.institution_name)}</strong><br/><small class="muted-note">${escapeHtml(r.institution_type)}</small></td>
          <td>${escapeHtml(r.city)}, ${escapeHtml(r.state)}</td>
          <td>${escapeHtml(r.contact_person)}<br/><small class="muted-note">${escapeHtml(r.official_email)}</small></td>
          <td>${erpSummary}</td>
          <td><span class="badge ${stBadge}">${escapeHtml(r.status)}</span></td>
          <td>${actions}</td>
        `;
        reqBody.appendChild(tr);
      });
    }

    // Registered Universities Matrix
    const usageMap = {};
    (m.by_tenant || []).forEach((u) => {
      usageMap[u.tenant_id] = u;
    });
    const tBody = $("sa-tenants-tbody");
    tBody.innerHTML = "";
    (data.institutions || []).forEach((inst) => {
      const u = usageMap[inst.tenant_id] || {};
      const syncCls =
        inst.sync_status === "GREEN" ? "badge-green" : inst.sync_status === "YELLOW" ? "badge-amber" : "badge-red";
      const stCls = inst.status === "active" ? "badge-green" : "badge-red";
      const nextStatus = inst.status === "active" ? "inactive" : "active";
      const toggleLabel = inst.status === "active" ? "Deactivate" : "Activate";

      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><code>${escapeHtml(inst.tenant_id)}</code></td>
        <td><strong>${escapeHtml(inst.name)}</strong><br/><small class="muted-note">${escapeHtml(inst.location)}</small></td>
        <td>${escapeHtml(inst.erp_name || "Managed")}<br/><small class="muted-note">${escapeHtml((inst.connector || {}).schedule_interval || "6h")} schedule</small></td>
        <td><span class="badge ${syncCls}">${escapeHtml(inst.sync_status)}</span></td>
        <td>${inst.indexed_documents || 0}</td>
        <td>${u.total_queries || 0} <small class="muted-note">(${u.avg_latency_ms || 0} ms)</small></td>
        <td><span class="badge ${stCls}">${escapeHtml(inst.status)}</span></td>
        <td>
          <div class="table-actions">
            <button type="button" class="btn btn-secondary btn-xs" data-manage-sync="${escapeHtml(inst.tenant_id)}">Manage ERP &amp; KB</button>
            <button type="button" class="btn btn-outline btn-xs" data-toggle-tenant="${escapeHtml(inst.tenant_id)}" data-next-status="${nextStatus}">${toggleLabel}</button>
          </div>
        </td>
      `;
      tBody.appendChild(tr);
    });

    await loadSuperAdminLogs(state.saLogFilter);
  }

  async function loadSuperAdminLogs(level = "") {
    state.saLogFilter = level;
    const q = level ? `?level=${encodeURIComponent(level)}` : "";
    const res = await api(`/api/superadmin/logs${q}`);
    const tbody = $("sa-logs-tbody");
    tbody.innerHTML = "";
    (res.logs || []).forEach((l) => {
      const cls = l.level === "error" ? "badge-red" : l.level === "warn" ? "badge-amber" : "badge-blue";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${escapeHtml(formatUtc(l.created_at))}</td>
        <td><code>${escapeHtml(l.tenant_id)}</code></td>
        <td>${escapeHtml(l.actor_id)} <small class="muted-note">(${escapeHtml(l.actor_role)})</small></td>
        <td><span class="badge ${cls}">${escapeHtml(l.level)}</span></td>
        <td><strong>${escapeHtml(l.action)}</strong></td>
        <td>${escapeHtml(l.detail)}</td>
      `;
      tbody.appendChild(tr);
    });
  }

  // ======================== EVENT WIRING ========================
  function bindEvents() {
    $("nav-home").addEventListener("click", (e) => {
      e.preventDefault();
      loadLandingData();
      switchView("landing");
    });

    $("uni-search").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      const filtered = state.universities.filter(
        (u) => u.name.toLowerCase().includes(q) || u.location.toLowerCase().includes(q) || u.tenant_id.includes(q)
      );
      renderUniversityCards(filtered);
    });

    $("uni-grid").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-access-tenant]");
      if (!btn) return;
      const tid = btn.dataset.accessTenant;
      if (state.user && state.token && state.user.tenant_id === tid && state.user.role !== "tenant_admin") {
        openStudentDashboard(tid);
      } else {
        openUniversityLogin(tid);
      }
    });

    const openRegister = () => {
      $("reg-success-card").classList.add("hidden");
      switchView("register");
    };
    $("btn-register-top").addEventListener("click", openRegister);
    $("btn-hero-register").addEventListener("click", openRegister);
    $("btn-option-b-register").addEventListener("click", openRegister);
    $("btn-back-from-register").addEventListener("click", () => switchView("landing"));
    $("btn-back-from-login").addEventListener("click", () => switchView("landing"));

    $("btn-admin-portal").addEventListener("click", () => openUniversityLogin("platform"));
    $("btn-footer-superadmin").addEventListener("click", () => openUniversityLogin("platform"));

    $("btn-open-workspace").addEventListener("click", routeAuthenticatedUser);
    $("btn-logout").addEventListener("click", async () => {
      try {
        await api("/api/auth/logout", { method: "POST" });
      } catch (_) {}
      state.token = "";
      state.user = null;
      sessionStorage.removeItem("campus_ai_token");
      updateSessionBar();
      await loadLandingData();
      switchView("landing");
      showToast("Signed out safely.", "info");
    });

    // Login events
    $("btn-refresh-captcha").addEventListener("click", refreshChallenge);
    $("klerp-login-form").addEventListener("submit", submitLogin);
    const bridgeLoginBtn = $("btn-klerp-bridge-login");
    if (bridgeLoginBtn) {
      bridgeLoginBtn.addEventListener("click", () => {
        const typedRoll = ($("login-username") && $("login-username").value.trim()) || "";
        if (isKlerpExtActive()) {
          showToast("Checking active KLERP session & syncing roll number in real time…", "info");
          window.postMessage(
            {
              type: "CAMPUS_AI_BRIDGE_LOGIN",
              apiBase: window.location.origin,
              tenantId: state.selectedTenantId || "klu",
              preferredRollNo: typedRoll,
            },
            "*"
          );
        } else {
          showToast(
            "Sign in with any Roll No + Password above, then click '⚡ Sync Live ERP' (supports Extension, 1-Click Bookmarklet & Instant Paste)!",
            "info"
          );
          if ($("login-username") && !typedRoll) $("login-username").focus();
        }
      });
    }

    // Student dashboard & SSO ERP Portal events
    const liveSyncBtn = $("btn-live-erp-sync");
    if (liveSyncBtn) {
      liveSyncBtn.addEventListener("click", () => openLiveSyncModal());
    }
    const closeSyncModalBtn = $("btn-close-live-sync-modal");
    if (closeSyncModalBtn) {
      closeSyncModalBtn.addEventListener("click", closeLiveSyncModal);
    }
    const modalExtSyncBtn = $("btn-modal-ext-sync");
    if (modalExtSyncBtn) {
      modalExtSyncBtn.addEventListener("click", () => {
        if (isKlerpExtActive()) {
          triggerLiveErpSyncForCurrentUser();
        } else {
          showToast(
            "Extension not detected in this browser — use Option 2 (1-Click Bookmarklet) or Option 3 (Instant Paste) right below, or load extension/ in chrome://extensions!",
            "info"
          );
        }
      });
    }
    const modalSwitchKlerpBtn = $("btn-modal-switch-klerp");
    if (modalSwitchKlerpBtn) {
      modalSwitchKlerpBtn.addEventListener("click", () => {
        const roll = (state.user && state.user.external_id) || "";
        if (isKlerpExtActive()) {
          showToast(`Opening fresh KLERP sign-in for Roll No ${roll}…`, "info");
          window.postMessage({ type: "CAMPUS_AI_SWITCH_KLERP_ROLL", rollNo: roll }, "*");
        } else {
          window.open(
            `https://newerp.kluniversity.in/index.php?r=site%2Flogin#campus_ai_roll=${encodeURIComponent(roll)}`,
            "_blank",
            "noopener,noreferrer"
          );
        }
      });
    }
    const rawPasteBtn = $("btn-submit-raw-klerp-paste");
    if (rawPasteBtn) {
      rawPasteBtn.addEventListener("click", async () => {
        const raw = ($("raw-klerp-paste-box") && $("raw-klerp-paste-box").value.trim()) || "";
        if (!raw) {
          showToast("Paste copied text from your KLERP Results, CGPA, Attendance, or Profile page first.", "error");
          return;
        }
        rawPasteBtn.disabled = true;
        rawPasteBtn.textContent = "Syncing…";
        try {
          const tid = state.selectedTenantId || (state.user && state.user.tenant_id) || "klu";
          const res = await api(`/api/tenants/${encodeURIComponent(tid)}/erp/parse-sync`, {
            method: "POST",
            body: JSON.stringify({ raw_content: raw }),
          });
          $("raw-klerp-paste-box").value = "";
          closeLiveSyncModal();
          showToast(
            `✓ Synced Roll ${res.roll_no} live data (${(res.synced_sections || []).join(", ")}) to MongoDB!`,
            "success"
          );
          await refreshActiveStudentViewsFromMongo(true);
        } catch (err) {
          showToast(err.message, "error");
        } finally {
          rawPasteBtn.disabled = false;
          rawPasteBtn.textContent = "Parse & Update Live ERP Data →";
        }
      });
    }

    $("stu-erp-link").addEventListener("click", () => openErpPortal("home"));
    $("btn-back-to-ai").addEventListener("click", () => {
      switchView("student");
      window.location.hash = "ai-assistant";
    });
    $("student-chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      sendStudentQuestion($("student-chat-input").value);
    });
    bindAiCopilotAndVoiceEvents();
    $("btn-clear-chat").addEventListener("click", async () => {
      const tid = state.selectedTenantId;
      await api(`/api/tenants/${encodeURIComponent(tid)}/chat/history`, { method: "DELETE" });
      state.chatHistory = [];
      $("student-messages").innerHTML = "";
      showToast("Chat history cleared.", "info");
    });

    // Registration form events
    document.querySelectorAll('input[name="has_erp"]').forEach((radio) => {
      radio.addEventListener("change", (e) => toggleHasErpFields(e.target.value === "yes"));
    });
    $("institution-reg-form").addEventListener("submit", submitInstitutionRegistration);

    // ERP Sync Admin events
    $("sync-tenant-selector").addEventListener("change", async (e) => {
      state.syncAdminTenantId = e.target.value;
      await refreshSyncDashboardData();
    });
    $("btn-switch-to-superadmin").addEventListener("click", openSuperAdminDashboard);
    $("btn-sync-now").addEventListener("click", () => runSyncAction(false));
    $("btn-rebuild-kb").addEventListener("click", () => runSyncAction(true));
    $("btn-open-upload").addEventListener("click", () =>
      $("panel-upload-dataset").scrollIntoView({ behavior: "smooth" })
    );
    $("btn-open-schedule").addEventListener("click", () =>
      $("panel-schedule-config").scrollIntoView({ behavior: "smooth" })
    );
    $("btn-scroll-history").addEventListener("click", () =>
      $("panel-sync-history").scrollIntoView({ behavior: "smooth" })
    );

    $("dataset-file-input").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      $("dataset-filename").value = file.name;
      const reader = new FileReader();
      reader.onload = () => {
        $("dataset-content-area").value = String(reader.result || "");
      };
      reader.readAsText(file);
    });

    $("btn-load-sample-delta").addEventListener("click", () => {
      $("dataset-filename").value = "erp_2026_circular_delta.csv";
      $("dataset-content-area").value = [
        "doc_id,category,question,answer,source_id,_deleted",
        'ERP-2026-01,exams,When is the Summer Supplementary Registration window?,"According to the latest ERP Exam Section circular, Summer Term & Supplementary Registration opens from 18 May 2026 to 25 May 2026 via the ERP Academic Registration module.",ERP-CIRCULAR-01,false',
        'ERP-2026-02,placements,What is the AI & Cloud Special Placement Drive schedule?,"The AI & Cloud Engineering Special Placement Drive runs in August 2026 for eligible 3rd and 4th year students registered in ERP Career Choice.",ERP-CIRCULAR-02,false',
      ].join("\n");
      showToast("Loaded sample ERP circular update CSV into editor.", "info");
    });

    $("dataset-upload-form").addEventListener("submit", submitDatasetUpload);
    $("schedule-config-form").addEventListener("submit", saveScheduleConfig);

    // Super Admin events
    $("btn-refresh-superadmin").addEventListener("click", refreshSuperAdminData);
    $("sa-requests-tbody").addEventListener("click", async (e) => {
      const appBtn = e.target.closest("[data-approve-req]");
      const rejBtn = e.target.closest("[data-reject-req]");
      if (appBtn) {
        const reqId = appBtn.dataset.approveReq;
        appBtn.disabled = true;
        try {
          const res = await api(`/api/superadmin/requests/${reqId}/approve`, {
            method: "POST",
            body: JSON.stringify({ notes: "Approved via Super Admin Console" }),
          });
          showToast(
            `Approved & provisioned '${res.tenant.tenant_id}' (Admin ID: ${res.provisioned_admin_id})`,
            "success"
          );
          await refreshSuperAdminData();
          await loadLandingData();
        } catch (err) {
          showToast(err.message, "error");
        } finally {
          appBtn.disabled = false;
        }
      } else if (rejBtn) {
        const reqId = rejBtn.dataset.rejectReq;
        try {
          await api(`/api/superadmin/requests/${reqId}/reject`, {
            method: "POST",
            body: JSON.stringify({ notes: "Declined during administrative review" }),
          });
          showToast(`Rejected registration request #${reqId}`, "info");
          await refreshSuperAdminData();
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });

    $("sa-tenants-tbody").addEventListener("click", async (e) => {
      const syncBtn = e.target.closest("[data-manage-sync]");
      const toggleBtn = e.target.closest("[data-toggle-tenant]");
      if (syncBtn) {
        await openSyncAdminDashboard(syncBtn.dataset.manageSync);
      } else if (toggleBtn) {
        const tid = toggleBtn.dataset.toggleTenant;
        const nextStatus = toggleBtn.dataset.nextStatus;
        try {
          await api(`/api/superadmin/tenants/${encodeURIComponent(tid)}/status`, {
            method: "POST",
            body: JSON.stringify({ status: nextStatus }),
          });
          showToast(`Set '${tid}' status to ${nextStatus}`, "success");
          await refreshSuperAdminData();
          await loadLandingData();
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });

    document.querySelectorAll("[data-log-level]").forEach((pill) => {
      pill.addEventListener("click", async () => {
        document.querySelectorAll("[data-log-level]").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        await loadSuperAdminLogs(pill.dataset.logLevel);
      });
    });

    $("btn-browse-mongo").addEventListener("click", async () => {
      const col = $("sa-collection-select").value;
      try {
        const res = await api(`/api/superadmin/database/collections/${encodeURIComponent(col)}?limit=15`);
        const pre = $("sa-mongo-preview");
        pre.textContent = JSON.stringify(res, null, 2);
        pre.classList.remove("hidden");
        showToast(`Retrieved ${res.documents.length} of ${res.total_matching} records from MongoDB '${col}'`, "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("btn-trigger-backup").addEventListener("click", async () => {
      try {
        const res = await api("/api/superadmin/database/backup", { method: "POST" });
        showToast(`Zero-loss backup saved (${res.status}) at ${formatUtc(res.exported_at)}`, "success");
        await refreshSuperAdminData();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("btn-export-mongo").addEventListener("click", async () => {
      try {
        const snap = await api("/api/superadmin/database/export");
        const blob = new Blob([JSON.stringify(snap, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `campus-ai-mongodb-snapshot-${Date.now()}.json`;
        a.click();
        URL.revokeObjectURL(url);
        showToast("Exported full MongoDB snapshot JSON.", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  // ======================== AI COPILOT STUDIO, VOICE & ADMIN INTELLIGENCE (SUITES 1–5) ========================
  function speakTextAloud(text, langCode = "en") {
    if (!("speechSynthesis" in window) || !text) return;
    window.speechSynthesis.cancel();
    const utt = new SpeechSynthesisUtterance(String(text).replace(/[#*`_~]/g, "").slice(0, 700));
    utt.lang = langCode === "te" ? "te-IN" : langCode === "hi" ? "hi-IN" : "en-IN";
    window.speechSynthesis.speak(utt);
  }

  function startVoiceInput() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      showToast("Voice recognition requires Chrome or Edge browser.", "error");
      return;
    }
    const micBtn = $("btn-voice-mic");
    const langSel = $("chat-lang-select");
    const lc = (langSel && langSel.value) || "en";
    const rec = new SR();
    rec.lang = lc === "te" ? "te-IN" : lc === "hi" ? "hi-IN" : "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    if (micBtn) micBtn.classList.add("mic-listening");
    showToast(`Listening (${rec.lang})… Speak your campus question now.`, "info");
    rec.onresult = (ev) => {
      const transcript = ev.results && ev.results[0] && ev.results[0][0] ? ev.results[0][0].transcript : "";
      if (transcript) {
        $("student-chat-input").value = transcript;
        sendStudentQuestion(transcript);
      }
    };
    rec.onerror = () => showToast("Could not capture microphone audio.", "error");
    rec.onend = () => {
      if (micBtn) micBtn.classList.remove("mic-listening");
    };
    rec.start();
  }

  function renderDailyBriefing(briefing) {
    const box = $("ai-briefing-cards");
    if (!box) return;
    if (!briefing || !briefing.bullets) {
      box.innerHTML = "";
      return;
    }
    box.innerHTML = briefing.bullets
      .map(
        (b) => `
      <div class="ai-briefing-item">
        <strong>${escapeHtml(b.title)}</strong>
        <small>${escapeHtml(b.detail)}</small>
      </div>`
      )
      .join("");
  }

  async function toggleAiCopilotHub(forceOpen = null) {
    const hub = $("ai-copilot-hub");
    if (!hub) return;
    const willShow = forceOpen !== null ? forceOpen : hub.classList.contains("hidden");
    hub.classList.toggle("hidden", !willShow);
    if (willShow) {
      await switchAiTab(state.activeAiTab || "predictions");
      hub.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  async function switchAiTab(tabName) {
    state.activeAiTab = tabName;
    document.querySelectorAll("[data-ai-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.aiTab === tabName);
    });
    ["predictions", "career", "multimodal", "agentic"].forEach((t) => {
      const pane = $(`ai-pane-${t}`);
      if (pane) pane.classList.toggle("hidden", t !== tabName);
    });
    if (tabName === "predictions") await loadAiPredictions();
    if (tabName === "career") await loadAiCareerCopilot();
    if (tabName === "multimodal") await loadSavedStudyPacks();
    if (tabName === "agentic") await loadAgenticTickets();
  }

  async function loadAiPredictions() {
    const out = $("ai-predictions-output");
    if (!out || !state.user) return;
    const tid = state.selectedTenantId || state.user.tenant_id;
    const tgtCgpa = Number(($("ai-target-cgpa") && $("ai-target-cgpa").value) || 9.0);
    const tgtAtt = Number(($("ai-target-att") && $("ai-target-att").value) || 75);
    const upCr = Number(($("ai-upcoming-credits") && $("ai-upcoming-credits").value) || 20);
    try {
      const data = await api(
        `/api/tenants/${encodeURIComponent(tid)}/ai/predictions?target_cgpa=${tgtCgpa}&target_attendance_pct=${tgtAtt}&upcoming_credits=${upCr}`
      );
      const cp = data.cgpa_prediction;
      const ap = data.attendance_prediction;
      out.innerHTML = `
        <div class="ai-subcard" style="margin-bottom:14px">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">
            <strong style="color:#a5b4fc;font-size:14.5px">🎯 Target CGPA "What-If" Forecast — Roll No ${escapeHtml(data.roll_no)}</strong>
            <span class="badge ${cp.feasible_in_one_term ? "badge-green" : "badge-amber"}">${escapeHtml(cp.merit_scholarship_status)}</span>
          </div>
          <p style="margin:4px 0 8px;font-size:13.5px;color:#e2e8f0">
            Current CGPA: <strong>${cp.current_cgpa != null ? cp.current_cgpa : "Unsynced"}</strong> (${cp.earned_credits} earned credits) →
            Required SGPA over next <strong>${cp.upcoming_credits} credits</strong> for <strong>${cp.target_cgpa} CGPA</strong>:
            <strong style="color:${cp.feasible_in_one_term ? "#34d399" : "#fbbf24"};font-size:16px">${cp.required_sgpa}</strong>
            ${cp.feasible_in_one_term ? "(Achievable next term!)" : `(Max reachable in 1 term: ${cp.max_possible_cgpa_next_term})`}
          </p>
          <p class="muted-note" style="margin:0">${escapeHtml(cp.recommended_grade_mix)}</p>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Course</th>
                <th>Attended</th>
                <th>Current %</th>
                <th>Risk Status</th>
                <th>Safe Skips (>=${ap.target_pct}%)</th>
                <th>Classes Needed (>=${ap.target_pct}%)</th>
                <th>AI Advice</th>
              </tr>
            </thead>
            <tbody>
              ${(ap.subjects || [])
                .map((s) => {
                  const cls =
                    s.risk_level === "SAFE"
                      ? "badge-green"
                      : s.risk_level === "WARNING_BORDERLINE"
                      ? "badge-amber"
                      : "badge-red";
                  return `
                  <tr>
                    <td><code>${escapeHtml(s.code)}</code><br/><small>${escapeHtml(s.course)}</small></td>
                    <td>${s.conducted > 0 ? `${s.attended} / ${s.conducted}` : "—"}</td>
                    <td><strong>${s.conducted > 0 ? `${s.current_pct}%` : "Unsynced"}</strong></td>
                    <td><span class="badge ${cls}">${escapeHtml(s.risk_level.replace(/_/g, " "))}</span></td>
                    <td><strong>${s.conducted > 0 ? s.safe_skips_above_target : "—"}</strong></td>
                    <td><strong>${s.conducted > 0 ? s.classes_needed_for_target : "—"}</strong></td>
                    <td><small>${escapeHtml(s.ai_recommendation)}</small></td>
                  </tr>`;
                })
                .join("")}
            </tbody>
          </table>
        </div>
      `;
    } catch (err) {
      out.innerHTML = `<p class="muted-note">Prediction error: ${escapeHtml(err.message)}</p>`;
    }
  }

  async function loadAiCareerCopilot() {
    const out = $("ai-career-output");
    if (!out || !state.user) return;
    const tid = state.selectedTenantId || state.user.tenant_id;
    try {
      const data = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/career`);
      state.latestAtsResume = data.ats_resume_markdown || "";
      out.innerHTML = `
        <div class="ai-subcard" style="margin-bottom:12px">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
            <div>
              <span class="badge badge-green">${escapeHtml(data.placement_tier)}</span>
              <h3 style="margin:6px 0 2px">${escapeHtml(data.full_name)} (${escapeHtml(data.roll_no)}) · CGPA: ${data.cgpa != null ? data.cgpa : "Sync KLERP"}</h3>
              <small class="muted-note">Top Graded Courses: ${escapeHtml((data.top_academic_strengths || []).join(" · ") || "Sync KLERP results to populate")}</small>
            </div>
            <button type="button" class="btn btn-primary btn-sm" id="btn-download-ats-resume">
              ⬇ Download ATS Resume (.md)
            </button>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr><th>Career Role Track</th><th>AI Fit Score</th><th>CGPA Cutoff</th><th>Matched Courses</th><th>Skill Gaps to Close</th></tr>
            </thead>
            <tbody>
              ${(data.recommended_tracks || [])
                .map(
                  (t) => `
                <tr>
                  <td><strong>${escapeHtml(t.title)}</strong></td>
                  <td><span class="badge ${t.fit_score >= 75 ? "badge-green" : "badge-amber"}">${t.fit_score}% Fit</span></td>
                  <td>${t.min_cgpa}+ (${t.meets_cgpa_cutoff ? "✓ Eligible" : "Boost CGPA"})</td>
                  <td><small>${escapeHtml((t.evidence_courses || []).join(", ") || "Core curriculum")}</small></td>
                  <td><small>${escapeHtml((t.skill_gaps_to_close || []).join(" · "))}</small></td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;
      const dlBtn = $("btn-download-ats-resume");
      if (dlBtn) {
        dlBtn.onclick = () => {
          const blob = new Blob([state.latestAtsResume], { type: "text/markdown;charset=utf-8" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `ATS_Resume_${data.roll_no}.md`;
          a.click();
          URL.revokeObjectURL(url);
          showToast(`Downloaded ATS Resume for Roll No ${data.roll_no}!`, "success");
        };
      }
      await loadNextInterviewQuestion();
    } catch (err) {
      out.innerHTML = `<p class="muted-note">${escapeHtml(err.message)}</p>`;
    }
  }

  async function loadNextInterviewQuestion() {
    if (!state.user) return;
    const tid = state.selectedTenantId || state.user.tenant_id;
    const track = ($("ai-interview-track") && $("ai-interview-track").value) || "sde";
    const q = await api(
      `/api/tenants/${encodeURIComponent(tid)}/ai/mock-interview/question?track_id=${encodeURIComponent(track)}&index=${state.interviewIndex}`
    );
    state.interviewIndex += 1;
    state.currentInterviewQid = q.qid;
    if ($("ai-interview-question-box")) {
      $("ai-interview-question-box").textContent = `Q (${q.qid.toUpperCase()}): ${q.question}`;
    }
    if ($("ai-interview-feedback")) $("ai-interview-feedback").innerHTML = "";
  }

  async function submitInterviewEvaluation() {
    const ans = ($("ai-interview-answer") && $("ai-interview-answer").value.trim()) || "";
    if (ans.length < 10) {
      showToast("Write at least a 1–2 sentence technical answer first.", "error");
      return;
    }
    const tid = state.selectedTenantId || state.user.tenant_id;
    const btn = $("btn-eval-interview");
    btn.disabled = true;
    try {
      const res = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/mock-interview/evaluate`, {
        method: "POST",
        body: JSON.stringify({ qid: state.currentInterviewQid, answer_text: ans }),
      });
      $("ai-interview-feedback").innerHTML = `
        <div class="ai-subcard" style="border-color:#6366f1">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:6px">
            <strong>Score: ${res.score} / 100</strong>
            <span class="badge ${res.score >= 75 ? "badge-green" : "badge-amber"}">${escapeHtml(res.verdict)}</span>
          </div>
          <p style="font-size:12.5px;margin:4px 0;color:#bbf7d0">✓ Covered concepts: ${escapeHtml((res.matched_concepts || []).join(", ") || "Basic overview")}</p>
          <p style="font-size:12.5px;margin:4px 0;color:#fde68a">⚡ Add next time: ${escapeHtml((res.missing_concepts || []).join(", ") || "None — comprehensive!")}</p>
          <p style="font-size:12.5px;margin:6px 0 0;color:#cbd5e1"><strong>Reference Answer:</strong> ${escapeHtml(res.model_answer)}</p>
        </div>
      `;
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  function renderStudyPackCard(pack) {
    const out = $("ai-studypack-output");
    if (!out || !pack) return;
    const h = pack.extracted_highlights || {};
    out.innerHTML = `
      <div class="ai-subcard">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px">
          <h3 style="margin:0">📚 ${escapeHtml(pack.title)} (<code>${escapeHtml(pack.pack_id)}</code>)</h3>
          <span class="badge badge-blue">${pack.flashcards.length} Flashcards · ${pack.quiz.length} Quiz MCQs</span>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">
          ${(h.deadlines_and_dates || []).map((d) => `<span class="badge badge-amber">📅 ${escapeHtml(d)}</span>`).join("")}
          ${(h.fee_amounts || []).map((a) => `<span class="badge badge-green">💰 ${escapeHtml(a)}</span>`).join("")}
          ${(h.course_codes || []).map((c) => `<span class="badge badge-blue">📘 ${escapeHtml(c)}</span>`).join("")}
        </div>
        <h4 style="margin:8px 0 6px;color:#cbd5e1">Executive Summary</h4>
        <ul style="margin:0 0 12px;padding-left:18px;font-size:13px;color:#e2e8f0">
          ${(pack.executive_summary || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("")}
        </ul>

        <h4 style="margin:8px 0 6px;color:#cbd5e1">Revision Flashcards</h4>
        <div class="ai-flashcards-grid">
          ${(pack.flashcards || [])
            .map(
              (f) => `
            <div class="ai-flashcard">
              <strong>${escapeHtml(f.front)}</strong>
              <p>${escapeHtml(f.back)}</p>
            </div>`
            )
            .join("")}
        </div>

        <h4 style="margin:8px 0 6px;color:#cbd5e1">Interactive 5-Question Practice Quiz (Click an option to check)</h4>
        <div>
          ${(pack.quiz || [])
            .map(
              (q, qi) => `
            <div style="margin-bottom:12px;padding:10px;border-radius:10px;background:rgba(15,23,42,0.55)" data-quiz-block="${qi}" data-correct="${q.correct_index}">
              <strong style="font-size:13px;color:#f8fafc">Q${q.q_no}. ${escapeHtml(q.question)}</strong>
              <div style="margin-top:6px">
                ${(q.options || [])
                  .map(
                    (opt, oi) =>
                      `<button type="button" class="ai-quiz-opt" data-opt-idx="${oi}">${escapeHtml(opt)}</button>`
                  )
                  .join("")}
              </div>
            </div>`
            )
            .join("")}
        </div>
      </div>
    `;
    out.querySelectorAll("[data-quiz-block]").forEach((blk) => {
      const corr = Number(blk.dataset.correct);
      blk.querySelectorAll(".ai-quiz-opt").forEach((btn) => {
        btn.addEventListener("click", () => {
          const chosen = Number(btn.dataset.optIdx);
          blk.querySelectorAll(".ai-quiz-opt").forEach((b, idx) => {
            b.classList.toggle("correct", idx === corr);
            if (idx === chosen && chosen !== corr) b.classList.add("wrong");
          });
        });
      });
    });
  }

  async function loadSavedStudyPacks() {
    if (!state.user) return;
    const tid = state.selectedTenantId || state.user.tenant_id;
    const res = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/study-packs`);
    if (res.packs && res.packs.length) {
      renderStudyPackCard(res.packs[0]);
    }
  }

  async function loadAgenticTickets(latestLetter = "") {
    const out = $("ai-agentic-output");
    if (!out || !state.user) return;
    const tid = state.selectedTenantId || state.user.tenant_id;
    const res = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/tickets`);
    const tickets = res.tickets || [];
    out.innerHTML = `
      ${
        latestLetter
          ? `<div class="ai-subcard" style="margin-bottom:12px;border-color:#22c55e">
               <strong style="color:#86efac">✓ Auto-Drafted Counsellor Representation Submitted to MongoDB:</strong>
               <pre style="white-space:pre-wrap;font-size:12.5px;color:#e2e8f0;margin:8px 0 0">${escapeHtml(latestLetter)}</pre>
             </div>`
          : ""
      }
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Ticket ID</th><th>Category</th><th>Routed To</th><th>Summary</th><th>Status</th><th>Created</th></tr></thead>
          <tbody>
            ${
              tickets.length
                ? tickets
                    .map(
                      (t) => `
                  <tr>
                    <td><code>${escapeHtml(t.ticket_id)}</code></td>
                    <td>${escapeHtml(t.category)}</td>
                    <td>${escapeHtml(t.assigned_to)}</td>
                    <td>${escapeHtml(t.summary)}</td>
                    <td><span class="badge badge-green">${escapeHtml(t.status)}</span></td>
                    <td>${escapeHtml(formatUtc(t.created_at))}</td>
                  </tr>`
                    )
                    .join("")
                : `<tr><td colspan="6" class="muted-note">No agentic letters or support tickets submitted yet for this roll number.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;
  }

  async function refreshAdminAiIntelligence(tid) {
    const box = $("admin-ai-intelligence-body");
    if (!box) return;
    try {
      const data = await api(`/api/admin/tenants/${encodeURIComponent(tid)}/ai/intelligence`);
      const sb = data.sentiment_breakdown || {};
      const gaps = data.knowledge_gaps || [];
      const tkts = data.agentic_support_tickets || [];
      box.innerHTML = `
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px">
          <span class="badge ${data.anomaly_status === "NORMAL" ? "badge-green" : "badge-red"}">
            Anomaly Status: ${escapeHtml(data.anomaly_status)} (Grievance Ratio: ${data.grievance_spike_pct}%)
          </span>
          <span class="badge badge-blue">Analyzed Queries: ${data.total_analyzed_queries}</span>
          <span class="badge badge-amber">Detected Knowledge Gaps: ${data.knowledge_gaps_detected}</span>
          <span class="badge badge-green">Positive/Info: ${(sb.positive || 0) + (sb.informational || 0)}</span>
          <span class="badge badge-red">Urgent Grievances: ${sb.urgent_grievance || 0}</span>
          <span class="badge badge-blue">Student Agentic Tickets: ${tkts.length}</span>
        </div>
        ${
          gaps.length
            ? `
          <h4 style="margin:6px 0 8px">Unanswered / Low-Confidence Student Queries — 1-Click Auto-Publish FAQ</h4>
          <div class="table-wrap" style="margin-bottom:14px">
            <table class="data-table">
              <thead><tr><th>Student Question</th><th>Count</th><th>Draft Verified Answer (Editable)</th><th>Action</th></tr></thead>
              <tbody>
                ${gaps
                  .map(
                    (g, gi) => `
                  <tr>
                    <td><strong>${escapeHtml(g.sample_question)}</strong><br/><small class="muted-note">Category: ${escapeHtml(g.suggested_category)}</small></td>
                    <td>${g.occurrences}×</td>
                    <td><input type="text" id="gap-ans-${gi}" value="${escapeHtml(g.draft_answer)}" style="width:100%" /></td>
                    <td>
                      <button
                        type="button"
                        class="btn btn-primary btn-xs"
                        data-pub-gap="${gi}"
                        data-gap-q="${escapeHtml(g.sample_question)}"
                        data-gap-cat="${escapeHtml(g.suggested_category)}"
                      >
                        ✨ Publish to Vector KB
                      </button>
                    </td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>`
            : `<p class="muted-note" style="margin:6px 0 12px">✓ Zero unanswered knowledge gaps detected in recent chat telemetry.</p>`
        }
        ${
          tkts.length
            ? `
          <h4 style="margin:8px 0">Recent Agentic Student Requests &amp; Support Tickets (${tkts.length})</h4>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Ticket</th><th>Roll No</th><th>Category</th><th>Summary</th><th>Assigned To</th><th>Status</th></tr></thead>
              <tbody>
                ${tkts
                  .slice(0, 6)
                  .map(
                    (t) => `
                  <tr>
                    <td><code>${escapeHtml(t.ticket_id)}</code></td>
                    <td><strong>${escapeHtml(t.external_id)}</strong> (${escapeHtml(t.student_name)})</td>
                    <td>${escapeHtml(t.category)}</td>
                    <td>${escapeHtml(t.summary)}</td>
                    <td>${escapeHtml(t.assigned_to)}</td>
                    <td><span class="badge badge-amber">${escapeHtml(t.status)}</span></td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>`
            : ""
        }
      `;
      box.querySelectorAll("[data-pub-gap]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const gi = btn.dataset.pubGap;
          const q = btn.dataset.gapQ;
          const cat = btn.dataset.gapCat || "academics";
          const ans = ($(`gap-ans-${gi}`) && $(`gap-ans-${gi}`).value.trim()) || "";
          btn.disabled = true;
          btn.textContent = "Indexing…";
          try {
            const res = await api(`/api/admin/tenants/${encodeURIComponent(tid)}/ai/publish-faq`, {
              method: "POST",
              body: JSON.stringify({ question: q, answer: ans, category: cat }),
            });
            showToast(`✓ Indexed ${res.doc_id} into live Vector Knowledge Base!`, "success");
            await refreshSyncDashboardData();
          } catch (err) {
            showToast(err.message, "error");
            btn.disabled = false;
            btn.textContent = "✨ Publish to Vector KB";
          }
        });
      });
    } catch (err) {
      box.innerHTML = `<p class="muted-note">${escapeHtml(err.message)}</p>`;
    }
  }

  function bindAiCopilotAndVoiceEvents() {
    const toggleHubBtn = $("btn-toggle-ai-hub");
    if (toggleHubBtn) toggleHubBtn.addEventListener("click", () => toggleAiCopilotHub());
    const bannerHubBtn = $("btn-open-ai-hub-banner");
    if (bannerHubBtn) bannerHubBtn.addEventListener("click", () => toggleAiCopilotHub(true));

    document.querySelectorAll("[data-ai-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchAiTab(btn.dataset.aiTab));
    });

    const predBtn = $("btn-run-predictions");
    if (predBtn) predBtn.addEventListener("click", loadAiPredictions);

    const nextIvBtn = $("btn-next-interview-q");
    if (nextIvBtn) nextIvBtn.addEventListener("click", loadNextInterviewQuestion);
    const ivTrackSel = $("ai-interview-track");
    if (ivTrackSel) ivTrackSel.addEventListener("change", loadNextInterviewQuestion);
    const evalIvBtn = $("btn-eval-interview");
    if (evalIvBtn) evalIvBtn.addEventListener("click", submitInterviewEvaluation);

    // Multimodal PDF / Circular upload & sample loader
    const sampleCircBtn = $("btn-load-sample-circular");
    if (sampleCircBtn) {
      sampleCircBtn.addEventListener("click", () => {
        $("ai-doc-title").value = "End-Sem Exam & Merit Scholarship Circular 2026-27";
        $("ai-doc-text").value = [
          "KL University Office of the Controller of Examinations — Official Circular dated 10 December 2026.",
          "All B.Tech students registered in 25SC2107E and 24CS2101R must maintain a minimum 75% attendance eligibility to download End-Semester Halltickets.",
          "The End-Semester Examination Fee of Rs. 2,500 must be paid through the KLERP Fee Payments portal on or before 18 December 2026 without late fine.",
          "Merit Scholarship renewal requires maintaining a cumulative CGPA of 8.0 or above with zero active backlogs across Odd and Even semesters.",
          "Students with documented medical hospitalization between 5% and 10% shortage may submit a condonation representation to their assigned Faculty Counsellor before 15 December 2026.",
        ].join("\n");
      });
    }

    let pendingBase64Doc = "";
    let pendingDocFilename = "";
    const docFileInp = $("ai-doc-file");
    if (docFileInp) {
      docFileInp.addEventListener("change", (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        pendingDocFilename = file.name;
        $("ai-doc-title").value = file.name.replace(/\.[^.]+$/, "");
        const reader = new FileReader();
        reader.onload = () => {
          pendingBase64Doc = String(reader.result || "");
          showToast(`Loaded '${file.name}' — click Generate Summary, Flashcards & Quiz!`, "info");
        };
        reader.readAsDataURL(file);
      });
    }

    const buildPackBtn = $("btn-build-study-pack");
    if (buildPackBtn) {
      buildPackBtn.addEventListener("click", async () => {
        const tid = state.selectedTenantId || state.user.tenant_id;
        const title = ($("ai-doc-title") && $("ai-doc-title").value.trim()) || "Campus Study Pack";
        const rawText = ($("ai-doc-text") && $("ai-doc-text").value.trim()) || "";
        if (!rawText && !pendingBase64Doc) {
          showToast("Upload a PDF/TXT file or paste circular/notes text first (or click Load Sample).", "error");
          return;
        }
        buildPackBtn.disabled = true;
        buildPackBtn.textContent = "Analyzing Document…";
        try {
          const pack = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/study-pack`, {
            method: "POST",
            body: JSON.stringify({
              title,
              filename: pendingDocFilename,
              raw_text: rawText,
              base64_data: rawText ? "" : pendingBase64Doc,
            }),
          });
          pendingBase64Doc = "";
          renderStudyPackCard(pack);
          showToast(`Generated ${pack.flashcards.length} flashcards & ${pack.quiz.length}-question quiz!`, "success");
        } catch (err) {
          showToast(err.message, "error");
        } finally {
          buildPackBtn.disabled = false;
          buildPackBtn.textContent = "✨ Generate Summary, Flashcards & Quiz";
        }
      });
    }

    // Agentic workflows
    const letterBtn = $("btn-agentic-letter");
    if (letterBtn) {
      letterBtn.addEventListener("click", async () => {
        const tid = state.selectedTenantId || state.user.tenant_id;
        const reason = ($("ai-letter-reason") && $("ai-letter-reason").value.trim()) || "";
        letterBtn.disabled = true;
        try {
          const res = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/agentic-action`, {
            method: "POST",
            body: JSON.stringify({ action_type: "draft_counsellor_letter", reason }),
          });
          if ($("ai-letter-reason")) $("ai-letter-reason").value = "";
          showToast(`✓ Submitted representation ${res.ticket.ticket_id} to ${res.ticket.assigned_to}!`, "success");
          await loadAgenticTickets(res.letter);
        } catch (err) {
          showToast(err.message, "error");
        } finally {
          letterBtn.disabled = false;
        }
      });
    }

    const tktBtn = $("btn-agentic-ticket");
    if (tktBtn) {
      tktBtn.addEventListener("click", async () => {
        const tid = state.selectedTenantId || state.user.tenant_id;
        const category = ($("ai-ticket-category") && $("ai-ticket-category").value) || "Campus IT / ERP Portal";
        const reason = ($("ai-ticket-desc") && $("ai-ticket-desc").value.trim()) || "";
        tktBtn.disabled = true;
        try {
          const res = await api(`/api/tenants/${encodeURIComponent(tid)}/ai/agentic-action`, {
            method: "POST",
            body: JSON.stringify({ action_type: "raise_support_ticket", category, reason }),
          });
          if ($("ai-ticket-desc")) $("ai-ticket-desc").value = "";
          showToast(`✓ Support ticket ${res.ticket.ticket_id} created!`, "success");
          await loadAgenticTickets();
        } catch (err) {
          showToast(err.message, "error");
        } finally {
          tktBtn.disabled = false;
        }
      });
    }

    // Voice & Multilingual controls
    const micBtn = $("btn-voice-mic");
    if (micBtn) micBtn.addEventListener("click", startVoiceInput);
    const ttsBtn = $("btn-voice-tts-toggle");
    if (ttsBtn) {
      ttsBtn.addEventListener("click", () => {
        state.autoSpeakTts = !state.autoSpeakTts;
        ttsBtn.textContent = state.autoSpeakTts ? "🔊" : "🔈";
        if (!state.autoSpeakTts && "speechSynthesis" in window) window.speechSynthesis.cancel();
        showToast(
          state.autoSpeakTts ? "Auto voice read-aloud enabled (EN/TE/HI)." : "Auto voice read-aloud muted.",
          "info"
        );
      });
    }
    const langSel = $("chat-lang-select");
    if (langSel) {
      langSel.addEventListener("change", (e) => {
        state.chatLanguage = e.target.value;
        showToast(`AI response language set to ${e.target.options[e.target.selectedIndex].text}`, "info");
      });
    }

    const adminAiRefresh = $("btn-refresh-admin-ai");
    if (adminAiRefresh) {
      adminAiRefresh.addEventListener("click", () => refreshAdminAiIntelligence(state.syncAdminTenantId || "klu"));
    }
  }

  // ======================== BOOTSTRAP ========================
  async function init() {
    bindEvents();
    await loadLandingData();
    if (state.token) {
      try {
        const me = await api("/api/auth/me");
        state.user = me.user;
        updateSessionBar();
      } catch (_) {
        state.token = "";
        sessionStorage.removeItem("campus_ai_token");
        updateSessionBar();
      }
    }
  }

  init();
})();
