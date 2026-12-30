(() => {
  "use strict";

  const href = window.location.href;
  let lastPayloadSig = "";

  // Convenience helper: if Campus AI opened KLERP login with #campus_ai_roll=<rollNo>, pre-fill username box
  function maybePrefillRollNumber() {
    const m = (window.location.hash || "").match(/campus_ai_roll=([^&]+)/);
    if (!m) return;
    const roll = decodeURIComponent(m[1]).trim();
    if (!roll) return;
    const userInp = document.querySelector(
      '#loginform-username, input[name="LoginForm[username]"], input[name*="username" i]'
    );
    if (userInp && !userInp.value) {
      userInp.value = roll;
      userInp.dispatchEvent(new Event("input", { bubbles: true }));
      const pwdInp = document.querySelector(
        '#loginform-password, input[name="LoginForm[password]"], input[type="password"]'
      );
      if (pwdInp) pwdInp.focus();
    }
  }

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
    badge.style.background = ok ? "#0f766e" : "#b45309";
    badge.style.color = "#ffffff";
    badge.textContent = text;
    badge.style.opacity = "1";
    clearTimeout(badge._hideTimer);
    badge._hideTimer = setTimeout(() => {
      badge.style.opacity = "0";
    }, 5000);
  }

  function cleanText(el) {
    return (el ? el.textContent || "" : "").replace(/\s+/g, " ").trim();
  }

  function detectLoggedRollNo() {
    const bodyText = document.body ? document.body.innerText || "" : "";
    const labeled = bodyText.match(
      /(?:University\s*ID|Student\s*ID|Roll\s*No|Admission\s*No|ID\s*No)\s*[:\-]?\s*(\d{9,10})\b/i
    );
    if (labeled) return labeled[1];
    const tenDigit = bodyText.match(/\b(2[0-9]{9})\b/);
    return tenDigit ? tenDigit[1] : "";
  }

  function sendScrapedPayload(payload) {
    const detected = payload.detected_roll_no || detectLoggedRollNo();
    if (detected) payload.detected_roll_no = detected;
    const sig = JSON.stringify(payload);
    if (sig === lastPayloadSig) return;
    lastPayloadSig = sig;
    chrome.runtime.sendMessage({ type: "KLERP_DATA_SCRAPED", payload }, (resp) => {
      if (resp && resp.synced) {
        showSyncBadge(
          `✓ Synced Roll ${detected || ""} to Campus AI (${(resp.sections || []).join(", ") || "live"})`,
          true
        );
      } else if (resp && resp.roll_mismatch) {
        showSyncBadge(
          `KLERP is logged in as ${resp.klerp_roll_no} (Campus AI expects ${resp.expected_roll_no})`,
          false
        );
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
    let detectedRoll = "";
    let detectedName = "";
    document.querySelectorAll("table").forEach((tbl) => {
      const headers = Array.from(tbl.querySelectorAll("thead th, tr:first-child th")).map((th) =>
        cleanText(th).toLowerCase()
      );
      if (!headers.some((h) => h.includes("course code"))) return;
      const idx = (needle) => headers.findIndex((h) => h.includes(needle));
      const iRoll = headers.findIndex(
        (h) => h.includes("university id") || h.includes("student id") || h.includes("roll")
      );
      const iStuName = idx("student name");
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
        if (!detectedRoll && iRoll >= 0 && tds[iRoll]) {
          const rtxt = cleanText(tds[iRoll]);
          if (/^\d{9,10}$/.test(rtxt)) detectedRoll = rtxt;
        }
        if (!detectedName && iStuName >= 0 && tds[iStuName]) {
          detectedName = cleanText(tds[iStuName]);
        }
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
      detected_roll_no: detectedRoll || undefined,
      student_profile: detectedName ? { full_name: detectedName } : undefined,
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

  // 3. Parse STUDENT PROFILE page
  function scrapeProfile() {
    const prof = {};
    let roll = detectLoggedRollNo();
    document.querySelectorAll("table tr").forEach((tr) => {
      const cells = Array.from(tr.querySelectorAll("th, td")).map(cleanText);
      for (let i = 0; i < cells.length - 1; i += 2) {
        const k = (cells[i] || "").toLowerCase();
        const v = (cells[i + 1] || "").trim();
        if (!v) continue;
        if (!roll && (k.includes("id") || k.includes("roll")) && /^\d{9,10}$/.test(v)) roll = v;
        if ((k.includes("student name") || k === "name") && !prof.full_name) prof.full_name = v;
        if ((k.includes("branch") || k.includes("department") || k.includes("program")) && !prof.department) prof.department = v;
        if (k.includes("email") && v.includes("@") && !prof.email) prof.email = v;
        if (k.includes("section") && !prof.section) prof.section = v;
        if ((k.includes("academic year") || k.includes("study year")) && !prof.academic_year) prof.academic_year = v;
      }
    });
    if (Object.keys(prof).length) {
      sendScrapedPayload({
        source_page: "viewprofileindi",
        detected_roll_no: roll || undefined,
        student_profile: prof,
      });
    }
  }

  // 4. Parse FEE ORDERS page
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

  // 5. Parse TIMETABLE page
  function scrapeTimetable() {
    const days = [];
    document.querySelectorAll("table").forEach((tbl) => {
      tbl.querySelectorAll("tbody tr").forEach((tr) => {
        const cols = Array.from(tr.querySelectorAll("th, td")).map(cleanText).filter(Boolean);
        if (cols.length >= 4 && /^(mon|tue|wed|thu|fri|sat)/i.test(cols[0])) {
          days.push({
            day: cols[0],
            slot1: cols[1] || "—",
            slot2: cols[2] || "—",
            slot3: cols.slice(3).join(" · ") || "—",
          });
        }
      });
    });
    if (days.length) {
      sendScrapedPayload({ source_page: "timetable", timetable: days });
    }
  }

  function runScraper() {
    maybePrefillRollNumber();
    const low = href.toLowerCase();
    if (low.includes("semendresult") || low.includes("searchgetmycgpa")) {
      scrapeExamResults();
    } else if (low.includes("studentdailyattendance") || low.includes("attendance")) {
      scrapeAttendance();
    } else if (low.includes("viewprofileindi")) {
      scrapeProfile();
    } else if (low.includes("my_fee_orders")) {
      scrapeFeeOrders();
    } else if (low.includes("timetable")) {
      scrapeTimetable();
    }
  }

  runScraper();

  const observer = new MutationObserver(() => {
    clearTimeout(observer._t);
    observer._t = setTimeout(runScraper, 600);
  });
  if (document.body) {
    observer.observe(document.body, { childList: true, subtree: true });
  }
})();
