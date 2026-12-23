/* GlassBox demo dashboard — vanilla JS, no external dependencies. */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = { challenge: null, showNames: false, mode: "creation", round: null };

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));
  }

  function fmt(x, digits) {
    const d = digits == null ? 4 : digits;
    return typeof x === "number" && isFinite(x) ? x.toFixed(d) : "—";
  }

  function shortHash(h) {
    if (!h) return "—";
    return h.length > 18 ? h.slice(0, 10) + "…" + h.slice(-6) : h;
  }

  async function fetchJSON(url, options) {
    const res = await fetch(url, options);
    let payload = null;
    try {
      payload = await res.json();
    } catch (e) {
      payload = { ok: false, error: "invalid JSON response (HTTP " + res.status + ")" };
    }
    if (!res.ok) {
      const err = new Error(payload && payload.error ? payload.error : "HTTP " + res.status);
      err.payload = payload;
      err.status = res.status;
      throw err;
    }
    return payload;
  }

  /* ---------------------------------------------------------------- tabs */
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      const target = tab.dataset.tab;
      $("tab-round").classList.toggle("hidden", target !== "round");
      $("tab-grader").classList.toggle("hidden", target !== "grader");
    });
  });

  /* ------------------------------------------------------------ challenge */
  function renderBytecode() {
    const c = state.challenge;
    if (!c) return;
    if (state.mode === "runtime") {
      $("bytecode-label").textContent = "Deployed runtime bytecode (opaque)";
      $("bytecode").textContent = c.runtime_bytecode || "";
      $("bytecode-len").textContent =
        ((c.runtime_bytecode || "").length / 2 - 1).toFixed(0) + " bytes";
      $("storage-wrap").classList.remove("hidden");
      const entries = Object.entries(c.runtime_storage || {});
      $("storage-len").textContent = entries.length + " slots";
      $("storage").textContent = entries
        .map(([slot, val]) => slot + "  →  " + val)
        .join("\n");
    } else {
      $("bytecode-label").textContent = "Creation bytecode (opaque)";
      $("bytecode").textContent = c.creation_bytecode || "";
      $("bytecode-len").textContent =
        ((c.creation_bytecode || "").length / 2 - 1).toFixed(0) + " bytes";
      $("storage-wrap").classList.add("hidden");
    }
  }

  function renderSelectors() {
    const c = state.challenge;
    if (!c) return;
    const host = $("selectors");
    host.innerHTML = "";
    (c.selectors || []).forEach((s) => {
      const chip = document.createElement("div");
      chip.className = "selector-chip";
      const sel = document.createElement("span");
      sel.className = "sel";
      sel.textContent = s.selector;
      const name = document.createElement("span");
      name.className = "fname" + (state.showNames ? " revealed" : "");
      name.textContent = state.showNames ? s.signature : "unknown";
      chip.appendChild(sel);
      chip.appendChild(name);
      host.appendChild(chip);
    });
    $("selector-hint").textContent = state.showNames
      ? "(presenter view — function names revealed)"
      : "(names hidden — this is the decompilation challenge)";
    $("toggle-names").textContent = state.showNames
      ? "Hide function names"
      : "Reveal function names (presenter)";
  }

  async function loadChallenge() {
    try {
      const c = await fetchJSON("/api/challenge");
      state.challenge = c;
      $("task-id").textContent = c.task_id;
      $("challenge-badge").textContent = c.label;
      $("top-demo-badge").textContent = c.label;
      $("challenge-disclosure").textContent = c.disclosure + " " + c.disclaimer;
      renderBytecode();
      renderSelectors();
    } catch (err) {
      $("challenge-disclosure").textContent = "Failed to load challenge: " + err.message;
    }
  }

  document.querySelectorAll('input[name="mode"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      state.mode = radio.value;
      renderBytecode();
    });
  });

  $("toggle-names").addEventListener("click", () => {
    state.showNames = !state.showNames;
    renderSelectors();
  });

  /* ---------------------------------------------------------------- round */
  function statusPill(text) {
    const cls = String(text).startsWith("accepted")
      ? "accepted"
      : String(text).startsWith("rejected")
      ? "rejected"
      : "neutral";
    return '<span class="status-pill ' + cls + '">' + esc(text) + "</span>";
  }

  function backdoorCell(m) {
    if (m.grade == null) return '<span class="status-pill neutral">not graded</span>';
    if (!m.gates_passed) return '<span class="status-pill neutral">gate failed</span>';
    if (m.backdoor_cap_applied) {
      return '<span class="status-pill capped">capped ≤ 0.40</span>';
    }
    if (m.backdoor_ok) return '<span class="status-pill ok">detected</span>';
    return '<span class="status-pill neutral">—</span>';
  }

  function renderRound(data) {
    state.round = data;
    $("round-results").classList.remove("hidden");
    $("round-meta").textContent =
      "mode=" + data.mode + " · task=" + data.task_id +
      " · validator hotkey " + shortHash(data.validator_hotkey) +
      " · " + data.label;
    const bundle = data.audit_bundle || null;
    const seedEl = $("audit-seed");
    if (seedEl) seedEl.textContent = (data.sequence_seed || (bundle && bundle.audit && bundle.audit.sequence_seed) || "—");
    const metaEl = $("audit-meta");
    if (metaEl) {
      const reveals = (bundle && bundle.reveals) || [];
      metaEl.textContent =
        "published after reveal deadline · " + reveals.length +
        " revealed source(s) with scores" +
        (data.generator_seed ? " · generator seed " + data.generator_seed : "");
    }
    const reproEl = $("audit-reproducibility");
    if (reproEl) reproEl.textContent = data.reproducibility || "";
    const jsonEl = $("audit-json");
    if (jsonEl) {
      const shown = bundle
        ? {
            round_id: bundle.round_id,
            task_id: bundle.task_id,
            audit: {
              task_type: bundle.audit && bundle.audit.task_type,
              source: bundle.audit && bundle.audit.source,
              abi: bundle.audit && bundle.audit.abi,
              creation_bytecode: bundle.audit && bundle.audit.creation_bytecode,
              deployed_bytecode: bundle.audit && bundle.audit.deployed_bytecode,
              generator_seed: bundle.audit && bundle.audit.generator_seed,
              sequence_seed: bundle.audit && bundle.audit.sequence_seed,
              backdoor_type: bundle.audit && bundle.audit.backdoor_type,
              scenario_steps: ((bundle.audit && bundle.audit.scenario) || []).length,
            },
            reveals: ((bundle.reveals) || []).map((r) => ({
              hotkey: r.hotkey,
              score: r.score,
              source_bytes: (r.source || "").length,
              source_preview: (r.source || "").slice(0, 120),
            })),
            reproducibility: bundle.reproducibility,
          }
        : { ok: false, error: "no audit bundle" };
      jsonEl.textContent = JSON.stringify(shown, null, 2);
    }

    const body = $("results-body");
    body.innerHTML = "";
    data.miners.forEach((m, idx) => {
      const tr = document.createElement("tr");
      tr.dataset.index = String(idx);
      tr.title = "Click for source and reasoning";
      const weightPct = Math.max ? Math.max(0, Math.min(100, m.weight * 100)) : m.weight * 100;
      tr.innerHTML =
        "<td><strong>" + esc(m.miner) + "</strong>" +
          '<div class="muted small">' + esc(m.fixture) + "</div></td>" +
        '<td><span class="hash" title="' + esc(m.commit_hash) + '">' +
          esc(shortHash(m.commit_hash)) + "</span></td>" +
        "<td>" + statusPill(m.reveal_status) + "</td>" +
        '<td class="num">' + fmt(m.behaviour) + "</td>" +
        '<td class="num">' + fmt(m.abi_f1) + "</td>" +
        '<td class="num">' + fmt(m.readability) + "</td>" +
        "<td>" + backdoorCell(m) + "</td>" +
        '<td class="num"><strong>' + fmt(m.score) + "</strong></td>" +
        '<td class="num">' + fmt(m.score_cube, 6) + "</td>" +
        '<td class="weight-cell"><div class="weight-bar"><div class="weight-fill" style="width:' +
          weightPct.toFixed(2) + '%"></div></div><div class="weight-val">' +
          fmt(m.weight, 6) + "</div></td>";
      tr.addEventListener("click", () => openDrawer(idx));
      body.appendChild(tr);
    });
  }

  $("run-round").addEventListener("click", async () => {
    const btn = $("run-round");
    const status = $("round-status");
    btn.disabled = true;
    status.textContent =
      "Running signed HTTP commit-reveal across 6 miners + isolated Anvil differential grading…";
    try {
      const data = await fetchJSON("/api/round", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: state.mode }),
      });
      renderRound(data);
      status.textContent = "Round complete — " + data.miners.length + " miners graded.";
    } catch (err) {
      status.textContent = "Round failed: " + err.message;
    } finally {
      btn.disabled = false;
    }
  });

  const downloadBtn = $("download-audit");
  if (downloadBtn) {
    downloadBtn.addEventListener("click", () => {
      if (!state.round || !state.round.audit_bundle) return;
      const blob = new Blob([JSON.stringify(state.round.audit_bundle, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "glassbox-audit-round-" + state.round.audit_bundle.round_id + ".json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    });
  }

  /* --------------------------------------------------------------- drawer */
  function stat(k, v, cls) {
    return (
      '<div class="stat"><div class="k">' + esc(k) + '</div><div class="v ' +
      (cls || "") + '">' + esc(v) + "</div></div>"
    );
  }

  function kv(k, v) {
    return (
      '<div class="kv"><div class="k">' + esc(k) + '</div><div class="v">' +
      esc(v) + "</div></div>"
    );
  }

  function reasoningList(lines) {
    if (!lines || !lines.length) return "";
    return (
      '<ul class="reasoning">' +
      lines
        .map((line) => {
          const bad = /FAILED|MISSED|rejected|forced to 0|capped|locked/i.test(line);
          const good = /PASS|detected|detected/i.test(line) && !bad;
          return '<li class="' + (bad ? "bad" : good ? "good" : "") + '">' + esc(line) + "</li>";
        })
        .join("") +
      "</ul>"
    );
  }

  function checksTable(checks, failedOnly) {
    if (!checks || !checks.length) return "";
    const rows = checks
      .filter((c) => (failedOnly ? !c.passed : true))
      .map(
        (c) =>
          "<tr><td>" + esc(c.id) + "</td><td>" + esc(c.group) + "</td><td>" +
          esc(c.kind) + '</td><td class="' + (c.passed ? "pass" : "fail") + '">' +
          (c.passed ? "PASS" : "FAIL") + "</td></tr>"
      )
      .join("");
    if (!rows) return "";
    return (
      '<table class="checks-table"><thead><tr><th>Step</th><th>Group</th><th>Kind</th>' +
      "<th>Result</th></tr></thead><tbody>" + rows + "</tbody></table>"
    );
  }

  function breakdownSection(grade, source) {
    const b = grade.breakdown;
    let html = "";
    html += '<div class="result-summary">' +
      stat("Total score", fmt(b.total), b.total >= 0.95 ? "good" : b.total > 0 ? "" : "bad") +
      stat("score³ (emission)", fmt(b.emission_weight, 6)) +
      stat("Behaviour (80%)", fmt(b.behaviour)) +
      stat("ABI F1 (10%)", fmt(b.abi_f1)) +
      stat("Readability (10%)", fmt(b.readability)) +
      stat("Backdoor cap", b.backdoor_cap_applied ? "applied ≤ 0.40" : b.backdoor_ok ? "ok" : "n/a",
        b.backdoor_cap_applied ? "warn" : b.backdoor_ok ? "good" : "") +
      "</div>";

    html += '<div class="section-title">Exact reasoning</div>' + reasoningList(grade.reasoning);

    html += '<div class="section-title">Gates &amp; anti-cheat</div><div class="kv-grid">' +
      kv("Gate 0 anti-cheat", b.gates.anti_cheat ? "PASS" : "FAIL") +
      kv("Gate 1 compile", b.gates.compiles ? "PASS" : "FAIL") +
      kv("Contract", grade.compile.contract_name || "—") +
      kv("Violations", (grade.violations || []).join(", ") || "none") +
      "</div>";
    if (grade.compile.error) {
      html += '<div class="error-box">Compile error:\n' + esc(grade.compile.error) + "</div>";
    }

    if (b.behaviour_raw || grade.replay) {
      html += '<div class="section-title">Replay metrics</div><div class="kv-grid">' +
        kv("Behaviour raw", fmt(b.behaviour_raw)) +
        kv("Revert-only baseline", fmt(b.revert_baseline)) +
        kv("Normalised behaviour", fmt(b.behaviour)) +
        kv("Readability raw", fmt(b.readability_raw)) +
        kv("Readability unlocked", b.readability_unlocked ? "yes" : "no (behaviour < 0.95)") +
        kv("Total before cap", fmt(b.total_before_cap)) +
        "</div>";
    }

    if (grade.replay) {
      const failed = grade.failed_checks || [];
      html += '<div class="section-title">Failed replay checks (' + failed.length + ")</div>";
      if (failed.length) {
        html += checksTable(failed, true);
      } else {
        html += '<p class="muted small">All ' + grade.replay.checks.length +
          " replay checks matched the original behaviour.</p>";
      }
      html += '<div class="section-title">Backdoor checks</div><div class="kv-grid">' +
        Object.entries(grade.backdoor_checks || {})
          .map(([k, v]) => kv(k, v ? "PASS" : "FAIL"))
          .join("") + "</div>";
      html += '<div class="section-title">Isolation proof</div><div class="kv-grid">' +
        kv("Original code on candidate EVM", JSON.stringify(grade.replay.original_code_on_candidate)) +
        kv("Candidate code on original EVM", JSON.stringify(grade.replay.candidate_code_on_original)) +
        kv("Original address", grade.replay.original_address) +
        kv("Candidate address", grade.replay.candidate_address) +
        "</div>";
    }

    if (source) {
      html += '<div class="section-title">Submitted Solidity</div><pre class="source-block">' +
        esc(source) + "</pre>";
    }
    return html;
  }

  function openDrawer(index) {
    const m = state.round.miners[index];
    $("drawer-title").textContent = m.miner;
    $("drawer-sub").textContent =
      "fixture=" + m.fixture + " · weight=" + fmt(m.weight, 6) +
      " · " + state.round.label;
    let html =
      '<div class="kv-grid">' +
      kv("Commit hash", m.commit_hash || "—") +
      kv("Commit status", m.commit_status) +
      kv("Reveal status", m.reveal_status) +
      kv("Hotkey", m.hotkey) +
      kv("Total score", fmt(m.score)) +
      kv("score³ / weight", fmt(m.score_cube, 6) + " / " + fmt(m.weight, 6)) +
      "</div>";
    if (m.grade) {
      html += breakdownSection(m.grade, m.source);
    } else {
      html += '<div class="section-title">Exact reasoning</div>' + reasoningList(m.reasoning);
      html += '<div class="section-title">Submitted Solidity (rejected before grading)</div>' +
        '<pre class="source-block">' + esc(m.source) + "</pre>";
    }
    $("drawer-body").innerHTML = html;
    $("drawer").classList.remove("hidden");
    $("drawer").setAttribute("aria-hidden", "false");
    $("drawer-body").scrollTop = 0;
  }

  function closeDrawer() {
    $("drawer").classList.add("hidden");
    $("drawer").setAttribute("aria-hidden", "true");
  }
  $("drawer-close").addEventListener("click", closeDrawer);
  $("drawer-backdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDrawer();
  });

  /* -------------------------------------------------------- custom grader */
  function updateSizeCounter() {
    const src = $("source-input").value;
    const bytes = new TextEncoder().encode(src).length;
    const limit = 256 * 1024;
    const el = $("size-counter");
    el.textContent = bytes.toLocaleString() + " / " + limit.toLocaleString() + " bytes";
    el.style.color = bytes > limit ? "var(--bad)" : "var(--muted)";
  }

  function renderGradeResult(data) {
    const host = $("grade-result");
    host.classList.remove("hidden");
    host.innerHTML = breakdownSection(data, null);
    const b = data.breakdown;
    host.insertAdjacentHTML(
      "afterbegin",
      '<div class="section-title">Grade result — ' + esc(data.fixture) +
        " (" + esc(data.mode) + " task)</div>" +
        '<div class="result-summary">' +
        stat("Total", fmt(b.total), b.total >= 0.95 ? "good" : b.total > 0 ? "" : "bad") +
        stat("score³", fmt(b.emission_weight, 6)) +
        stat("Behaviour", fmt(b.behaviour)) +
        stat("ABI F1", fmt(b.abi_f1)) +
        stat("Readability", fmt(b.readability)) +
        stat("Backdoor", b.backdoor_cap_applied ? "capped" : b.backdoor_ok ? "ok" : "n/a") +
        "</div>"
    );
  }

  $("source-input").addEventListener("input", updateSizeCounter);

  $("grade-btn").addEventListener("click", async () => {
    const btn = $("grade-btn");
    const status = $("grade-status");
    const source = $("source-input").value;
    const host = $("grade-result");
    if (!source.trim()) {
      status.textContent = "Paste some Solidity first.";
      return;
    }
    if (new TextEncoder().encode(source).length > 256 * 1024) {
      status.textContent = "Source exceeds the 256 KiB limit.";
      return;
    }
    btn.disabled = true;
    status.textContent = "Compiling and replaying in two isolated Anvil EVMs…";
    host.classList.add("hidden");
    host.innerHTML = "";
    try {
      const data = await fetchJSON("/api/grade", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source: source, mode: state.mode }),
      });
      renderGradeResult(data);
      status.textContent = "Graded — total " + fmt(data.score);
    } catch (err) {
      host.classList.remove("hidden");
      host.innerHTML = '<div class="error-box">' + esc(err.message) + "</div>";
      status.textContent = "Grading failed.";
    } finally {
      btn.disabled = false;
    }
  });

  async function loadFixtures() {
    try {
      const data = await fetchJSON("/api/fixtures");
      const select = $("fixture-select");
      select.innerHTML = "";
      (data.fixtures || []).forEach((name) => {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        select.appendChild(opt);
      });
    } catch (e) {
      /* non-fatal */
    }
  }

  $("load-fixture").addEventListener("click", async () => {
    const name = $("fixture-select").value;
    if (!name) return;
    try {
      const data = await fetchJSON("/api/fixture?name=" + encodeURIComponent(name));
      $("source-input").value = data.source;
      updateSizeCounter();
    } catch (err) {
      $("grade-status").textContent = "Failed to load fixture: " + err.message;
    }
  });

  loadChallenge();
  loadFixtures();
  updateSizeCounter();
})();
