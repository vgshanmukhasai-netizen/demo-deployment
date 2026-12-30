"use strict";

const KLERP_ORIGIN = "https://newerp.kluniversity.in/";
const PENDING_TTL_MS = 10 * 60 * 1000;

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
  for (const tbl of extractTables(html)) {
    const h = tbl.headers;
    if (!h.some((x) => x.includes("course code"))) continue;
    const idx = (needle) => h.findIndex((x) => x.includes(needle));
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
  const tables = extractTables(html);
  for (const tbl of tables) {
    for (const cols of tbl.rows) {
      if (cols.length < 2) continue;
      for (let i = 0; i < cols.length - 1; i += 2) {
        const k = (cols[i] || "").toLowerCase();
        const v = (cols[i + 1] || "").trim();
        if (!v) continue;
        if ((k.includes("student name") || k === "name") && !out.full_name) out.full_name = v;
        if ((k.includes("branch") || k.includes("department") || k.includes("program")) && !out.department) out.department = v;
        if (k.includes("email") && v.includes("@") && !out.email) out.email = v;
        if (k.includes("section") && !out.section) out.section = v;
      }
    }
  }
  return out;
}

function parseFeeOrdersHtml(html) {
  const orders = [];
  for (const tbl of extractTables(html)) {
    if (!tbl.headers.some((h) => h.includes("order") || h.includes("amount") || h.includes("fee"))) continue;
    for (const cols of tbl.rows) {
      if (cols.length >= 3) orders.push({ cols });
    }
  }
  return orders;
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
    const tabs = await chrome.tabs.query({ url: ["http://127.0.0.1/*", "http://localhost/*"] });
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

async function syncAllKlerpForActiveSession() {
  const res = await chrome.storage.session.get("campus_ai_session");
  const sess = res && res.campus_ai_session;
  if (!sess || !sess.token) {
    return { synced: false, reason: "no_campus_ai_session" };
  }

  try {
    const semHtml = await fetchKlerpPage("studentinfo%2Fstudentendexamresult%2Fsemendresult");
    if (isLoginPageHtml(semHtml)) {
      return { synced: false, needs_klerp_login: true };
    }

    const [profileHtml, feeHtml, circHtml, duesHtml] = await Promise.all([
      fetchKlerpPage("studentinfo%2Fstudentprofileinfo%2Fviewprofileindi").catch(() => ""),
      fetchKlerpPage("feepayments%2Fstudentfeeorderdetailsinfo%2Fmy_fee_orders").catch(() => ""),
      fetchKlerpPage("library%2Fborrowers%2Fmy_circulation_history").catch(() => ""),
      fetchKlerpPage("library%2Faccountlines%2Fmy_dues_history").catch(() => ""),
    ]);

    const parsedRes = parseSemEndResultHtml(semHtml);
    const parsedProf = parseProfileHtml(profileHtml);
    if (!parsedProf.full_name && parsedRes.student_name) {
      parsedProf.full_name = parsedRes.student_name;
    }
    const feeOrders = parseFeeOrdersHtml(feeHtml);
    const lib = parseLibraryHtml(circHtml, duesHtml);

    const payload = {
      source_page: "auto_full_sync",
      student_profile: Object.keys(parsedProf).length ? parsedProf : undefined,
      cgpa: parsedRes.cgpa,
      result_summary: parsedRes.result_summary,
      exam_results: parsedRes.exam_results.length ? parsedRes.exam_results : undefined,
      sgpa_history: parsedRes.sgpa_history.length ? parsedRes.sgpa_history : undefined,
      fee_orders: feeOrders.length ? feeOrders : undefined,
      library: lib,
    };

    const url = `${sess.apiBase.replace(/\/$/, "")}/api/tenants/${encodeURIComponent(sess.tenantId)}/erp/sync-live`;
    const postResp = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${sess.token}`,
      },
      body: JSON.stringify(payload),
    });

    if (!postResp.ok) {
      return { synced: false, status: postResp.status };
    }
    const data = await postResp.json();
    await notifyCampusAiTabs({
      type: "CAMPUS_AI_SYNC_COMPLETE",
      synced_sections: data.synced_sections || [],
      cgpa: parsedRes.cgpa,
    });
    return { synced: true, sections: data.synced_sections || [], cgpa: parsedRes.cgpa };
  } catch (err) {
    return { synced: false, error: String(err) };
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg) return;

  if (msg.type === "SET_CAMPUS_AI_SESSION") {
    chrome.storage.session.set(
      {
        campus_ai_session: {
          apiBase: msg.apiBase || "http://127.0.0.1:8000",
          tenantId: msg.tenantId || "klu",
          token: msg.token || "",
        },
      },
      () => {
        // Automatically pull the logged-in user's real KLERP data if KLERP session is active
        syncAllKlerpForActiveSession().then((r) => sendResponse({ ok: true, sync: r }));
      }
    );
    return true;
  }

  if (msg.type === "SYNC_ALL_KLERP") {
    syncAllKlerpForActiveSession().then((r) => sendResponse(r));
    return true;
  }

  if (msg.type === "OPEN_KLERP_URL") {
    const targetUrl = String(msg.url || "");
    if (!targetUrl.startsWith(KLERP_ORIGIN)) return;
    chrome.tabs.create({ url: targetUrl, active: true }, (tab) => {
      if (tab && tab.id && !isKlerpHome(targetUrl)) {
        const key = `pending_${tab.id}`;
        chrome.storage.session.set({
          [key]: { targetUrl, ts: Date.now() },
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
      try {
        const url = `${sess.apiBase.replace(/\/$/, "")}/api/tenants/${encodeURIComponent(sess.tenantId)}/erp/sync-live`;
        const resp = await fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${sess.token}`,
          },
          body: JSON.stringify(msg.payload || {}),
        });
        if (!resp.ok) {
          sendResponse({ synced: false, status: resp.status });
          return;
        }
        const data = await resp.json();
        await notifyCampusAiTabs({
          type: "CAMPUS_AI_SYNC_COMPLETE",
          synced_sections: data.synced_sections || [],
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

  // Whenever the user completes KLERP login and lands on Home, auto-sync ALL their real KLERP data!
  if (isKlerpHome(currentUrl) && changeInfo.status === "complete") {
    syncAllKlerpForActiveSession();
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

    if (isKlerpHome(currentUrl)) {
      chrome.storage.session.remove(key, () => {
        chrome.tabs.update(tabId, { url: entry.targetUrl });
      });
    }
  });
});

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.session.remove(`pending_${tabId}`);
});
