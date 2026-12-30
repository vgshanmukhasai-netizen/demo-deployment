(() => {
  "use strict";

  const href = window.location.href;
  let lastPayloadSig = "";

  function showSyncBadge(text, ok = true) {
    let badge = document.getElementById("campus-ai-sync-badge");
    if (!badge) {
      badge = document.createElement("div");
      badge.id = "campus-ai-sync-badge";
      Object.assign(badge.style, {
        position: "fixed",
        bottom: "16px",
        right: "16px",
        zIndex: "999999",
        padding: "8px 14px",
        borderRadius: "999px",
        fontSize: "12px",
        fontWeight: "700",
        fontFamily: "system-ui, -apple-system, sans-serif",
        boxShadow: "0 4px 16px rgba(0,0,0,0.22)",
        transition: "opacity 0.25s ease",
      });
      document.body.appendChild(badge);
    }
    badge.style.background = ok ? "#0f766e" : "#334155";
    badge.style.color = "#ffffff";
    badge.textContent = text;
    badge.style.opacity = "1";
    clearTimeout(badge._hideTimer);
    badge._hideTimer = setTimeout(() => {
      badge.style.opacity = "0";
    }, 4500);
  }

  function cleanText(el) {
    return (el ? el.textContent || "" : "").replace(/\s+/g, " ").trim();
  }

  function sendScrapedPayload(payload) {
    const sig = JSON.stringify(payload);
    if (sig === lastPayloadSig) return;
    lastPayloadSig = sig;
    chrome.runtime.sendMessage({ type: "KLERP_DATA_SCRAPED", payload }, (resp) => {
      if (resp && resp.synced) {
        showSyncBadge(`✓ Synced to Campus AI (${(resp.sections || []).join(", ") || "live"})`, true);
      }
    });
  }

  // 1. Parse SEM END EXAM RESULT & CGPA page
  function scrapeExamResults() {
    const bodyText = document.body ? document.body.innerText || "" : "";
    const cgpaMatch = bodyText.match(/CGPA\s*:\s*([0-9]+(?:\.[0-9]+)?)/i);
    const regCr = bodyText.match(/Registered Credits\s*:\s*([0-9.]+)/i);
    const decCr = bodyText.match(/Result Declared Credits\s*:\s*([0-9.]+)/i);
    const obtCr = bodyText.match(/Obtained Credits\s*:\s*([0-9.]+)/i);
    const awtCr = bodyText.match(/Result Awaiting Credits\s*:\s*([0-9.]+)/i);
    const cumPt = bodyText.match(/Cumulative\s*:\s*([0-9.]+)/i);
    const notDec = bodyText.match(/Result Not Yet Declared\s*:\s*([A-Z0-9,\s]+)/i);

    const rows = [];
    document.querySelectorAll("table").forEach((tbl) => {
      const headers = Array.from(tbl.querySelectorAll("thead th, tr:first-child th")).map((th) =>
        cleanText(th).toLowerCase()
      );
      if (!headers.some((h) => h.includes("course code"))) return;
      const idx = (needle) => headers.findIndex((h) => h.includes(needle));
      const iCode = idx("course code");
      const iName = idx("course name");
      const iGrade = headers.findIndex((h) => h === "grade");
      const iGP = idx("grade point");
      const iCr = idx("credits");
      const iProm = idx("promotion");
      const iYear = idx("academic year");
      const iSem = idx("reg sem");

      tbl.querySelectorAll("tbody tr").forEach((tr) => {
        const tds = Array.from(tr.querySelectorAll("td"));
        if (tds.length < 6) return;
        const code = iCode >= 0 && tds[iCode] ? cleanText(tds[iCode]) : "";
        const course = iName >= 0 && tds[iName] ? cleanText(tds[iName]) : "";
        if (!code || !course) return;
        rows.push({
          code,
          course,
          grade: iGrade >= 0 && tds[iGrade] ? cleanText(tds[iGrade]) : "",
          grade_point: iGP >= 0 && tds[iGP] ? Number(cleanText(tds[iGP])) || 0 : 0,
          credits: iCr >= 0 && tds[iCr] ? Number(cleanText(tds[iCr])) || 0 : 0,
          promotion: iProm >= 0 && tds[iProm] ? cleanText(tds[iProm]) : "P",
          academic_year: iYear >= 0 && tds[iYear] ? cleanText(tds[iYear]) : "",
          semester: iSem >= 0 && tds[iSem] ? cleanText(tds[iSem]) : "",
        });
      });
    });

    if (!cgpaMatch && !rows.length) return;

    // Group semester SGPAs
    const semBuckets = {};
    rows.forEach((r) => {
      const key = `${r.academic_year} ${r.semester}`.trim();
      if (!key) return;
      if (!semBuckets[key]) semBuckets[key] = { pts: 0, cr: 0, backlogs: 0 };
      if (r.credits > 0) {
        semBuckets[key].pts += r.grade_point * r.credits;
        semBuckets[key].cr += r.credits;
      }
      if (r.promotion && r.promotion.toUpperCase() !== "P") {
        semBuckets[key].backlogs += 1;
      }
    });
    const sgpaHistory = Object.entries(semBuckets).map(([semester, b]) => ({
      semester,
      sgpa: b.cr > 0 ? Number((b.pts / b.cr).toFixed(2)) : 0,
      credits: Number(b.cr.toFixed(1)),
      backlogs: b.backlogs,
    }));

    const payload = {
      source_page: "semendresult",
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
      exam_results: rows,
      sgpa_history: sgpaHistory.length ? sgpaHistory : undefined,
    };
    sendScrapedPayload(payload);
  }

  // 2. Parse ATTENDANCE REGISTER page
  function scrapeAttendance() {
    const yearSel = document.querySelector('select[name*="academic" i], select[id*="academic" i]');
    const semSel = document.querySelector('select[name*="semester" i], select[id*="semester" i]');
    const selectedYear =
      yearSel && yearSel.selectedOptions && yearSel.selectedOptions[0]
        ? cleanText(yearSel.selectedOptions[0])
        : "";
    const selectedSem =
      semSel && semSel.selectedOptions && semSel.selectedOptions[0]
        ? cleanText(semSel.selectedOptions[0])
        : "";

    const rows = [];
    document.querySelectorAll("table").forEach((tbl) => {
      const headers = Array.from(tbl.querySelectorAll("thead th, tr:first-child th")).map((th) =>
        cleanText(th).toLowerCase()
      );
      if (!headers.some((h) => h.includes("course") || h.includes("attended") || h.includes("percentage"))) return;

      const idx = (...needles) => headers.findIndex((h) => needles.some((n) => h.includes(n)));
      const iCode = idx("course code", "code");
      const iCourse = idx("course desc", "course name", "course title", "course");
      const iCond = idx("total conducted", "conducted");
      const iAtt = idx("total attended", "attended");
      const iPct = idx("percentage", "%");

      tbl.querySelectorAll("tbody tr").forEach((tr) => {
        const tds = Array.from(tr.querySelectorAll("td"));
        if (tds.length < 4) return;
        const code = iCode >= 0 && tds[iCode] ? cleanText(tds[iCode]) : cleanText(tds[1]);
        const course = iCourse >= 0 && tds[iCourse] ? cleanText(tds[iCourse]) : cleanText(tds[2]);
        const conducted = iCond >= 0 && tds[iCond] ? Number(cleanText(tds[iCond])) || 0 : 0;
        const attended = iAtt >= 0 && tds[iAtt] ? Number(cleanText(tds[iAtt])) || 0 : 0;
        let pct = iPct >= 0 && tds[iPct] ? parseFloat(cleanText(tds[iPct]).replace("%", "")) : NaN;
        if (Number.isNaN(pct) && conducted > 0) {
          pct = Number(((attended / conducted) * 100).toFixed(1));
        }
        if (!code || (!course && !conducted)) return;
        const marks = pct >= 95 ? 5 : pct >= 90 ? 4 : pct >= 85 ? 3 : pct >= 80 ? 2 : pct >= 75 ? 1 : 0;
        rows.push({
          code,
          course: course || code,
          attended,
          conducted,
          pct: Number.isNaN(pct) ? 0 : pct,
          marks,
          status: pct >= 75 ? "Eligible" : "Below 75%",
        });
      });
    });

    if (!rows.length) return;
    sendScrapedPayload({
      source_page: "attendance_register",
      attendance: rows,
      attendance_meta: {
        academic_year: selectedYear || "2026-2027",
        semester: selectedSem || "Odd Sem",
      },
    });
  }

  // 3. Parse FEE ORDERS page
  function scrapeFeeOrders() {
    const orders = [];
    document.querySelectorAll("table").forEach((tbl) => {
      const headers = Array.from(tbl.querySelectorAll("thead th, tr:first-child th")).map((th) =>
        cleanText(th).toLowerCase()
      );
      if (!headers.some((h) => h.includes("order") || h.includes("amount") || h.includes("fee"))) return;
      tbl.querySelectorAll("tbody tr").forEach((tr) => {
        const cols = Array.from(tr.querySelectorAll("td")).map(cleanText);
        if (cols.length >= 3) orders.push({ cols });
      });
    });
    if (!orders.length) return;
    sendScrapedPayload({ source_page: "my_fee_orders", fee_orders: orders });
  }

  function runScraper() {
    const low = href.toLowerCase();
    if (low.includes("semendresult") || low.includes("searchgetmycgpa")) {
      scrapeExamResults();
    } else if (low.includes("studentdailyattendance") || low.includes("attendance")) {
      scrapeAttendance();
    } else if (low.includes("my_fee_orders")) {
      scrapeFeeOrders();
    }
  }

  runScraper();

  // Re-run when KLERP dynamically loads tables (e.g. after clicking Search in Attendance Register)
  const observer = new MutationObserver(() => {
    clearTimeout(observer._t);
    observer._t = setTimeout(runScraper, 600);
  });
  if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true });
  }
})();
