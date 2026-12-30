"use strict";

const KLERP_ORIGIN = "https://newerp.kluniversity.in/";
const PENDING_TTL_MS = 10 * 60 * 1000;
const CAMPUS_AI_TAB_PATTERNS = [
  "https://*.vercel.app/*",
  "http://127.0.0.1/*",
  "http://localhost/*",
];

function isKlerpHome(url) {
  if (!url || !url.startsWith(KLERP_ORIGIN)) return false;
  return url.includes("r=site%2Findexindi") || url.includes("r=site/indexindi");
}

function normalizeUrl(url) {
  try {
    return decodeURIComponent(String(url || "")).toLowerCase();
  } catch (_) {
    return String(url || "").toLowerCase();
  }
}

function stripTags(html) {
  return String(html || "")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&#39;/gi, "'")
    .replace(/&quot;/gi, '"')
    .replace(/\s+/g, " ")
    .trim();
}

function isLoginPageHtml(html) {
  const low = String(html || "").toLowerCase();
  return (
    low.includes('id="login-form"') ||
    low.includes("loginform[username]") ||
    low.includes("enter verification code")
  );
}

function extractRollNumberFromHtml(html) {
  const text = stripTags(html);
  // Match labeled University ID / Roll No / Username or 10-digit KLU ID (e.g. 2200030123..2699999999)
  const labeled = text.match(/(?:University\s*ID|Student\s*ID|Roll\s*No|Admission\s*No|ID\s*No|Username)\s*[:\-]?\s*(\d{9,10})\b/i);
  if (labeled) return labeled[1];
  const tenDigit = text.match(/\b(2[0-9]{9})\b/);
  if (tenDigit) return tenDigit[1];
  return "";
}

function extractTables(html) {
  const tables = [];
  const tblMatches = String(html || "").match(/<table[\s\S]*?<\/table>/gi) || [];
  for (const tbl of tblMatches) {
    const headers = [];
    const thMatches = tbl.match(/<th[\s\S]*?<\/th>/gi) || [];
    for (const th of thMatches) headers.push(stripTags(th).toLowerCase());

    const tbodyMatch = tbl.match(/<tbody[\s\S]*?<\/tbody>/i);
    const bodyHtml = tbodyMatch ? tbodyMatch[0] : tbl;
    const trMatches = bodyHtml.match(/<tr[\s\S]*?<\/tr>/gi) || [];
    const rows = [];
    for (const tr of trMatches) {
      const tdMatches = tr.match(/<td[\s\S]*?<\/td>/gi) || [];
      if (!tdMatches.length) continue;
      rows.push(tdMatches.map(stripTags));
    }
    tables.push({ headers, rows });
  }
  return tables;
}

function parseSemEndResultHtml(html) {
  const text = stripTags(html);
  const cgpaMatch = text.match(/CGPA\s*:\s*([0-9]+(?:\.[0-9]+)?)/i);
  const regCr = text.match(/Registered Credits\s*:\s*([0-9.]+)/i);
  const decCr = text.match(/Result Declared Credits\s*:\s*([0-9.]+)/i);
  const obtCr = text.match(/Obtained Credits\s*:\s*([0-9.]+)/i);
  const awtCr = text.match(/Result Awaiting Credits\s*:\s*([0-9.]+)/i);
  const cumPt = text.match(/Cumulative\s*:\s*([0-9.]+)/i);
  const notDec = text.match(/Result Not Yet Declared\s*:\s*([A-Z0-9,\s]+?)(?:Degree Attainment|CGPA|$)/i);

  const examResults = [];
  let detectedStudentName = "";
  let detectedRollNo = "";
  for (const tbl of extractTables(html)) {
    const h = tbl.headers;
    if (!h.some((x) => x.includes("course code"))) continue;
    const idx = (needle) => h.findIndex((x) => x.includes(needle));
    const iRoll = h.findIndex((x) => x.includes("university id") || x.includes("student id") || x.includes("roll") || x === "id");
    const iNameStu = idx("student name");
    const iCode = idx("course code");
    const iName = idx("course name");
    const iGrade = h.findIndex((x) => x === "grade");
    const iGP = idx("grade point");
    const iCr = idx("credits");
    const iProm = idx("promotion");
    const iYear = idx("academic year");
    const iSem = idx("reg sem");

    for (const cols of tbl.rows) {
      if (cols.length < 6) continue;
      if (!detectedRollNo) {
        if (iRoll >= 0 && cols[iRoll] && /^\d{9,10}$/.test(cols[iRoll])) {
          detectedRollNo = cols[iRoll];
        } else {
          const foundId = cols.find((c) => /^2\d{9}$/.test(c));
          if (foundId) detectedRollNo = foundId;
        }
      }
      if (!detectedStudentName && iNameStu >= 0 && cols[iNameStu]) {
        detectedStudentName = cols[iNameStu];
      }
      const code = iCode >= 0 ? cols[iCode] : "";
      const course = iName >= 0 ? cols[iName] : "";
      if (!code || !course) continue;
      examResults.push({
        code,
        course,
        grade: iGrade >= 0 ? cols[iGrade] : "",
        grade_point: iGP >= 0 ? Number(cols[iGP]) || 0 : 0,
        credits: iCr >= 0 ? Number(cols[iCr]) || 0 : 0,
        promotion: iProm >= 0 ? cols[iProm] : "P",
        academic_year: iYear >= 0 ? cols[iYear] : "",
        semester: iSem >= 0 ? cols[iSem] : "",
      });
    }
  }

  const semBuckets = {};
  for (const r of examResults) {
    const key = `${r.academic_year} ${r.semester}`.trim();
    if (!key) continue;
    if (!semBuckets[key]) semBuckets[key] = { pts: 0, cr: 0, backlogs: 0 };
    if (r.credits > 0) {
      semBuckets[key].pts += r.grade_point * r.credits;
      semBuckets[key].cr += r.credits;
    }
    if (r.promotion && r.promotion.toUpperCase() !== "P") {
      semBuckets[key].backlogs += 1;
    }
  }
  const sgpaHistory = Object.entries(semBuckets).map(([semester, b]) => ({
    semester,
    sgpa: b.cr > 0 ? Number((b.pts / b.cr).toFixed(2)) : 0,
    credits: Number(b.cr.toFixed(1)),
    backlogs: b.backlogs,
  }));

  return {
    detected_roll_no: detectedRollNo || extractRollNumberFromHtml(html),
    student_name: detectedStudentName,
    cgpa: cgpaMatch ? Number(cgpaMatch[1]) : undefined,
    result_summary: {
      registered_credits: regCr ? Number(regCr[1]) : undefined,
      declared_credits: decCr ? Number(decCr[1]) : undefined,
      obtained_credits: obtCr ? Number(obtCr[1]) : undefined,
      awaiting_credits: awtCr ? Number(awtCr[1]) : undefined,
      cumulative_points: cumPt ? Number(cumPt[1]) : undefined,
      awaiting_courses: notDec
        ? notDec[1]
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        : [],
    },
    exam_results: examResults,
    sgpa_history: sgpaHistory,
  };
}

function parseProfileHtml(html) {
  const out = {};
  let detectedRoll = extractRollNumberFromHtml(html);
  const tables = extractTables(html);
  for (const tbl of tables) {
    for (const cols of tbl.rows) {
      if (cols.length < 2) continue;
      for (let i = 0; i < cols.length - 1; i += 2) {
        const k = (cols[i] || "").toLowerCase();
        const v = (cols[i + 1] || "").trim();
        if (!v) continue;
        if (!detectedRoll && (k.includes("id") || k.includes("roll") || k.includes("reg")) && /^\d{9,10}$/.test(v)) {
          detectedRoll = v;
        }
        if ((k.includes("student name") || k === "name" || k.includes("full name")) && !out.full_name) out.full_name = v;
        if ((k.includes("branch") || k.includes("department") || k.includes("program") || k.includes("specialization")) && !out.department) out.department = v;
        if (k.includes("email") && v.includes("@") && !out.email) out.email = v;
        if (k.includes("section") && !out.section) out.section = v;
        if ((k.includes("current year") || k.includes("study year") || k.includes("academic year")) && !out.academic_year) out.academic_year = v;
        if ((k.includes("counsellor") || k.includes("mentor")) && !out.counsellor) out.counsellor = v;
      }
    }
  }
  return { detected_roll_no: detectedRoll, profile: out };
}

function parseAttendanceHtml(html) {
  const rows = [];
  for (const tbl of extractTables(html)) {
    const h = tbl.headers;
    if (!h.some((x) => x.includes("attended") || x.includes("conducted") || x.includes("percentage"))) continue;
    const idx = (...needles) => h.findIndex((col) => needles.some((n) => col.includes(n)));
    const iCode = idx("course code", "code");
    const iCourse = idx("course desc", "course name", "course title", "course");
    const iCond = idx("total conducted", "conducted");
    const iAtt = idx("total attended", "attended");
    const iPct = idx("percentage", "%");

    for (const cols of tbl.rows) {
      if (cols.length < 4) continue;
      const code = iCode >= 0 && cols[iCode] ? cols[iCode] : cols[1];
      const course = iCourse >= 0 && cols[iCourse] ? cols[iCourse] : cols[2];
      const conducted = iCond >= 0 && cols[iCond] ? Number(cols[iCond]) || 0 : 0;
      const attended = iAtt >= 0 && cols[iAtt] ? Number(cols[iAtt]) || 0 : 0;
      let pct = iPct >= 0 && cols[iPct] ? parseFloat(cols[iPct].replace("%", "")) : NaN;
      if (Number.isNaN(pct) && conducted > 0) {
        pct = Number(((attended / conducted) * 100).toFixed(1));
      }
      if (!code || (!course && !conducted)) continue;
      const validPct = Number.isNaN(pct) ? 0 : pct;
      const marks = validPct >= 95 ? 5 : validPct >= 90 ? 4 : validPct >= 85 ? 3 : validPct >= 80 ? 2 : validPct >= 75 ? 1 : 0;
      rows.push({
        code,
        course: course || code,
        attended,
        conducted,
        pct: validPct,
        marks,
        status: validPct >= 75 ? "Eligible" : "Below 75%",
      });
    }
  }
  return rows;
}

function parseFeeOrdersHtml(html) {
  const orders = [];
  for (const tbl of extractTables(html)) {
    if (!tbl.headers.some((h) => h.includes("order") || h.includes("amount") || h.includes("fee") || h.includes("status"))) continue;
    for (const cols of tbl.rows) {
      if (cols.length >= 3) orders.push({ cols });
    }
  }
  return orders;
}

function parseCounsellorHtml(html) {
  const text = stripTags(html);
  const m = text.match(/(?:Counsellor|Mentor|Faculty\s*Advisor)\s*(?:Name)?\s*[:\-]\s*([A-Za-z .()\-]{4,60})(?:\s{2,}|Employee|ID|Mobile|Email|$)/i);
  return m ? m[1].trim() : "";
}

function parseLibraryHtml(circHtml, duesHtml) {
  const issued = [];
  for (const tbl of extractTables(circHtml)) {
    for (const cols of tbl.rows) {
      if (cols.length >= 3) {
        issued.push({ book: cols[1] || cols[0], due_date: cols[cols.length - 1] || "", renewals_left: 0 });
      }
    }
  }
  let fine = 0;
  for (const tbl of extractTables(duesHtml)) {
    for (const cols of tbl.rows) {
      const nums = cols.map((c) => parseFloat(c.replace(/[^0-9.]/g, ""))).filter((n) => !Number.isNaN(n));
      if (nums.length) fine += nums[nums.length - 1];
    }
  }
  return { borrow_limit: 4, currently_issued: issued.slice(0, 10), fine_due_inr: Math.round(fine) };
}

async function notifyCampusAiTabs(message) {
  try {
    const tabs = await chrome.tabs.query({ url: CAMPUS_AI_TAB_PATTERNS });
    for (const t of tabs) {
      if (t.id) {
        chrome.tabs.sendMessage(t.id, message).catch(() => {});
      }
    }
  } catch (_) {}
}

async function fetchKlerpPage(route) {
  const resp = await fetch(`${KLERP_ORIGIN}index.php?r=${route}`, {
    credentials: "include",
    redirect: "follow",
  });
  return resp.text();
}

async function collectLiveKlerpSnapshot() {
  const homeHtml = await fetchKlerpPage("site%2Findexindi");
  if (isLoginPageHtml(homeHtml)) {
    return { authenticated: false, needs_klerp_login: true };
  }

  const [semHtml, profileHtml, attHtml, feeHtml, circHtml, duesHtml, counsHtml] = await Promise.all([
    fetchKlerpPage("studentinfo%2Fstudentendexamresult%2Fsemendresult").catch(() => ""),
    fetchKlerpPage("studentinfo%2Fstudentprofileinfo%2Fviewprofileindi").catch(() => ""),
    fetchKlerpPage("studentattendance%2Fstudentdailyattendance%2Fsearchgetinput").catch(() => ""),
    fetchKlerpPage("feepayments%2Fstudentfeeorderdetailsinfo%2Fmy_fee_orders").catch(() => ""),
    fetchKlerpPage("library%2Fborrowers%2Fmy_circulation_history").catch(() => ""),
    fetchKlerpPage("library%2Faccountlines%2Fmy_dues_history").catch(() => ""),
    fetchKlerpPage("studentinfo%2Fstudentcouncellingdairy%2Fcounselling_diary_stuview").catch(() => ""),
  ]);

  const parsedRes = parseSemEndResultHtml(semHtml);
  const { detected_roll_no: profRoll, profile: parsedProf } = parseProfileHtml(profileHtml);
  const homeRoll = extractRollNumberFromHtml(homeHtml);
  const detectedRollNo = profRoll || parsedRes.detected_roll_no || homeRoll || "";

  if (!parsedProf.full_name && parsedRes.student_name) {
    parsedProf.full_name = parsedRes.student_name;
  }
  const counsellor = parsedProf.counsellor || parseCounsellorHtml(counsHtml) || "";
  const attRows = parseAttendanceHtml(attHtml);
  const feeOrders = parseFeeOrdersHtml(feeHtml);
  const lib = parseLibraryHtml(circHtml, duesHtml);

  return {
    authenticated: true,
    detected_roll_no: detectedRollNo,
    payload: {
      source_page: "auto_full_sync",
      detected_roll_no: detectedRollNo || undefined,
      student_profile: Object.keys(parsedProf).length ? parsedProf : undefined,
      counsellor: counsellor || undefined,
      cgpa: parsedRes.cgpa,
      result_summary: parsedRes.result_summary,
      exam_results: parsedRes.exam_results.length ? parsedRes.exam_results : undefined,
      sgpa_history: parsedRes.sgpa_history.length ? parsedRes.sgpa_history : undefined,
      attendance: attRows.length ? attRows : undefined,
      attendance_meta: attRows.length ? { academic_year: "2026-2027", semester: "Live KLERP" } : undefined,
      fee_orders: feeOrders.length ? feeOrders : undefined,
      library: lib,
    },
  };
}

async function syncAllKlerpForActiveSession(overrideExpectedRoll = "") {
  const res = await chrome.storage.session.get("campus_ai_session");
  const sess = res && res.campus_ai_session;
  if (!sess || !sess.token) {
    return { synced: false, reason: "no_campus_ai_session" };
  }
  const expectedRoll = (overrideExpectedRoll || sess.expectedRollNo || "").trim();

  try {
    const snap = await collectLiveKlerpSnapshot();
    if (!snap.authenticated) {
      return { synced: false, needs_klerp_login: true, expected_roll_no: expectedRoll };
    }

    // Strict Multi-Roll-Number Verification: never pollute Roll B with Roll A's open KLERP session!
    if (expectedRoll && snap.detected_roll_no && snap.detected_roll_no.toLowerCase() !== expectedRoll.toLowerCase()) {
      return {
        synced: false,
        roll_mismatch: true,
        klerp_roll_no: snap.detected_roll_no,
        expected_roll_no: expectedRoll,
      };
    }

    const url = `${sess.apiBase.replace(/\/$/, "")}/api/tenants/${encodeURIComponent(sess.tenantId)}/erp/sync-live`;
    const postResp = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${sess.token}`,
      },
      body: JSON.stringify(snap.payload),
    });

    if (!postResp.ok) {
      let errDetail = null;
      try {
        errDetail = await postResp.json();
      } catch (_) {}
      return {
        synced: false,
        status: postResp.status,
        roll_mismatch: postResp.status === 409,
        detail: errDetail && errDetail.detail,
      };
    }
    const data = await postResp.json();
    await notifyCampusAiTabs({
      type: "CAMPUS_AI_SYNC_COMPLETE",
      roll_no: snap.detected_roll_no || expectedRoll,
      synced_sections: data.synced_sections || [],
      cgpa: snap.payload.cgpa,
      student: data.student,
    });
    return {
      synced: true,
      roll_no: snap.detected_roll_no || expectedRoll,
      sections: data.synced_sections || [],
      cgpa: snap.payload.cgpa,
    };
  } catch (err) {
    return { synced: false, error: String(err) };
  }
}

async function bridgeLoginFromActiveKlerp(apiBase, tenantId, preferredRollNo = "") {
  try {
    const snap = await collectLiveKlerpSnapshot();
    if (!snap.authenticated || !snap.detected_roll_no) {
      return {
        ok: false,
        needs_klerp_login: true,
        preferred_roll_no: preferredRollNo,
      };
    }
    if (preferredRollNo && snap.detected_roll_no.toLowerCase() !== preferredRollNo.toLowerCase()) {
      return {
        ok: false,
        roll_mismatch: true,
        klerp_roll_no: snap.detected_roll_no,
        preferred_roll_no: preferredRollNo,
      };
    }

    const url = `${apiBase.replace(/\/$/, "")}/api/auth/${encodeURIComponent(tenantId)}/erp-bridge-login`;
    const body = Object.assign({}, snap.payload, {
      roll_no: snap.detected_roll_no,
      source_page: "klerp_bridge_login",
    });
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await resp.json();
    if (!resp.ok) {
      return { ok: false, error: (data && data.detail) || `HTTP ${resp.status}` };
    }
    await chrome.storage.session.set({
      campus_ai_session: {
        apiBase,
        tenantId,
        token: data.token,
        expectedRollNo: data.user.external_id,
      },
    });
    return { ok: true, login: data };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function clearKlerpCookiesAndOpenLogin(rollNo, targetUrl) {
  try {
    const cookies = await chrome.cookies.getAll({ domain: "newerp.kluniversity.in" });
    for (const c of cookies) {
      const protocol = c.secure ? "https:" : "http:";
      const cookieUrl = `${protocol}//${c.domain.replace(/^\./, "")}${c.path}`;
      await chrome.cookies.remove({ url: cookieUrl, name: c.name });
    }
  } catch (_) {}
  const hashSuffix = rollNo ? `#campus_ai_roll=${encodeURIComponent(rollNo)}` : "";
  const loginUrl = `${KLERP_ORIGIN}index.php?r=site%2Flogin${hashSuffix}`;
  chrome.tabs.create({ url: loginUrl, active: true }, (tab) => {
    if (tab && tab.id) {
      chrome.storage.session.set({
        [`pending_${tab.id}`]: {
          targetUrl: targetUrl || `${KLERP_ORIGIN}index.php?r=site%2Findexindi`,
          rollNo: rollNo || "",
          autoBridgeLogin: true,
          ts: Date.now(),
        },
      });
    }
  });
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return;

  if (msg.type === "SET_CAMPUS_AI_SESSION") {
    const expectedRollNo = String(msg.expectedRollNo || "").trim();
    chrome.storage.session.set(
      {
        campus_ai_session: {
          apiBase: msg.apiBase || "http://127.0.0.1:8000",
          tenantId: msg.tenantId || "klu",
          token: msg.token || "",
          expectedRollNo,
        },
      },
      () => {
        syncAllKlerpForActiveSession(expectedRollNo).then((r) => sendResponse({ ok: true, sync: r }));
      }
    );
    return true;
  }

  if (msg.type === "SYNC_ALL_KLERP") {
    syncAllKlerpForActiveSession(msg.expectedRollNo || "").then((r) => sendResponse(r));
    return true;
  }

  if (msg.type === "BRIDGE_LOGIN_FROM_KLERP") {
    bridgeLoginFromActiveKlerp(
      msg.apiBase || "http://127.0.0.1:8000",
      msg.tenantId || "klu",
      msg.preferredRollNo || ""
    ).then((r) => sendResponse(r));
    return true;
  }

  if (msg.type === "SWITCH_KLERP_ACCOUNT") {
    clearKlerpCookiesAndOpenLogin(msg.rollNo || "", msg.targetUrl || "").then(() =>
      sendResponse({ ok: true })
    );
    return true;
  }

  if (msg.type === "OPEN_KLERP_URL") {
    const targetUrl = String(msg.url || "");
    if (!targetUrl.startsWith(KLERP_ORIGIN)) return;
    const rollHint = msg.rollNo ? `#campus_ai_roll=${encodeURIComponent(msg.rollNo)}` : "";
    chrome.tabs.create({ url: targetUrl + rollHint, active: true }, (tab) => {
      if (tab && tab.id && !isKlerpHome(targetUrl)) {
        const key = `pending_${tab.id}`;
        chrome.storage.session.set({
          [key]: { targetUrl, rollNo: msg.rollNo || "", ts: Date.now() },
        });
      }
      sendResponse({ ok: true, tabId: tab ? tab.id : null });
    });
    return true;
  }

  if (msg.type === "KLERP_DATA_SCRAPED") {
    chrome.storage.session.get("campus_ai_session", async (res) => {
      const sess = res && res.campus_ai_session;
      if (!sess || !sess.token) {
        sendResponse({ synced: false, reason: "no_campus_ai_session" });
        return;
      }
      const payload = msg.payload || {};
      if (
        sess.expectedRollNo &&
        payload.detected_roll_no &&
        String(payload.detected_roll_no).toLowerCase() !== String(sess.expectedRollNo).toLowerCase()
      ) {
        sendResponse({
          synced: false,
          roll_mismatch: true,
          klerp_roll_no: payload.detected_roll_no,
          expected_roll_no: sess.expectedRollNo,
        });
        return;
      }
      try {
        const url = `${sess.apiBase.replace(/\/$/, "")}/api/tenants/${encodeURIComponent(sess.tenantId)}/erp/sync-live`;
        const resp = await fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sess.token}`,
          },
          body: JSON.stringify(payload),
        });
        if (!resp.ok) {
          sendResponse({ synced: false, status: resp.status });
          return;
        }
        const data = await resp.json();
        await notifyCampusAiTabs({
          type: "CAMPUS_AI_SYNC_COMPLETE",
          roll_no: payload.detected_roll_no || sess.expectedRollNo,
          synced_sections: data.synced_sections || [],
          student: data.student,
        });
        sendResponse({ synced: true, sections: data.synced_sections || [] });
      } catch (err) {
        sendResponse({ synced: false, error: String(err) });
      }
    });
    return true;
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const currentUrl = changeInfo.url || (tab && tab.url) || "";
  if (!currentUrl || !currentUrl.startsWith(KLERP_ORIGIN)) return;

  // Whenever ANY roll number completes KLERP login and lands on Home, auto-sync ALL their real KLERP data!
  if (isKlerpHome(currentUrl) && changeInfo.status === "complete") {
    chrome.storage.session.get(["campus_ai_session", `pending_${tabId}`], async (res) => {
      const sess = res && res.campus_ai_session;
      const pending = res && res[`pending_${tabId}`];
      if (sess && sess.token) {
        const syncRes = await syncAllKlerpForActiveSession();
        // If user wasn't logged in as that roll number yet (or clicked Switch/Login from KLERP), auto-bridge login!
        if (syncRes && syncRes.roll_mismatch && pending && pending.autoBridgeLogin && sess.apiBase) {
          const br = await bridgeLoginFromActiveKlerp(sess.apiBase, sess.tenantId || "klu");
          if (br && br.ok) {
            await notifyCampusAiTabs({ type: "CAMPUS_AI_BRIDGE_LOGIN_DONE", login: br.login });
          }
        }
      }
    });
  }

  const key = `pending_${tabId}`;
  chrome.storage.session.get(key, (res) => {
    const entry = res && res[key];
    if (!entry || !entry.targetUrl) return;

    if (Date.now() - Number(entry.ts || 0) > PENDING_TTL_MS) {
      chrome.storage.session.remove(key);
      return;
    }

    if (normalizeUrl(currentUrl) === normalizeUrl(entry.targetUrl)) {
      chrome.storage.session.remove(key);
      return;
    }

    if (isKlerpHome(currentUrl) && !isKlerpHome(entry.targetUrl)) {
      chrome.storage.session.remove(key, () => {
        chrome.tabs.update(tabId, { url: entry.targetUrl });
      });
    }
  });
});

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.session.remove(`pending_${tabId}`);
});
