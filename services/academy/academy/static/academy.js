/* Code Injection Range academy: progressive enhancements (no inline scripts; CSP script-src 'self'). */
(function () {
  "use strict";

  // Progress bars: width comes from data-pct (inline style attributes are blocked by the CSP).
  document.querySelectorAll("[data-pct]").forEach(function (el) {
    var pct = parseFloat(el.getAttribute("data-pct")) || 0;
    el.style.width = Math.max(0, Math.min(100, pct)) + "%";
  });

  // Confirmation prompts on destructive buttons.
  document.querySelectorAll("[data-confirm]").forEach(function (el) {
    el.addEventListener("click", function (ev) {
      if (!window.confirm(el.getAttribute("data-confirm"))) { ev.preventDefault(); }
    });
  });

  // ---------------------------------------------------------------- Labs page: filter without reloading.
  var form = document.getElementById("lab-filters");
  var grid = document.getElementById("lab-grid");
  if (form && grid) {
    var cards = Array.prototype.slice.call(grid.querySelectorAll(".lab-card"));
    var chips = Array.prototype.slice.call(form.querySelectorAll(".chip"));
    var difficulty = document.getElementById("f-difficulty");
    var status = document.getElementById("f-status");
    var engine = document.getElementById("f-engine");
    var search = document.getElementById("f-search");
    var empty = document.getElementById("lab-empty");
    var category = (chips.filter(function (c) { return c.classList.contains("on"); })[0] || {}).value || "";

    // A filtered GET rendered only the matching labs; let further changes go through the server once.
    var params = new URLSearchParams(window.location.search);
    var serverFiltered = ["category", "difficulty", "status", "engine", "q"].some(function (k) { return params.get(k); });

    function apply() {
      var q = (search.value || "").trim().toLowerCase();
      var shown = 0;
      cards.forEach(function (card) {
        var ok = (!category || card.getAttribute("data-category") === category) &&
          (!difficulty.value || card.getAttribute("data-difficulty") === difficulty.value) &&
          (!status.value || card.getAttribute("data-status") === status.value) &&
          (!engine.value || card.getAttribute("data-engine") === engine.value) &&
          (!q || (card.getAttribute("data-search") || "").indexOf(q) !== -1);
        card.classList.toggle("hidden", !ok);
        if (ok) { shown += 1; }
      });
      if (empty) { empty.classList.toggle("hidden", shown !== 0); }
      var next = new URLSearchParams();
      if (category) { next.set("category", category); }
      if (difficulty.value) { next.set("difficulty", difficulty.value); }
      if (status.value) { next.set("status", status.value); }
      if (engine.value) { next.set("engine", engine.value); }
      if (q) { next.set("q", q); }
      var qs = next.toString();
      window.history.replaceState(null, "", window.location.pathname + (qs ? "?" + qs : ""));
    }

    chips.forEach(function (chip) {
      chip.addEventListener("click", function (ev) {
        if (serverFiltered) { return; }
        ev.preventDefault();
        category = chip.value || "";
        chips.forEach(function (c) { c.classList.toggle("on", c === chip); });
        apply();
      });
    });
    [difficulty, status, engine].forEach(function (el) {
      el.addEventListener("change", function () { if (serverFiltered) { form.submit(); } else { apply(); } });
    });
    search.addEventListener("input", function () { if (!serverFiltered) { apply(); } });
    form.addEventListener("submit", function (ev) { if (!serverFiltered) { ev.preventDefault(); apply(); } });
  }

  // ---------------------------------------------------------------- Lab page: live completion status.
  var panel = document.getElementById("status");
  if (!panel || !panel.getAttribute("data-status-url")) { return; }
  var url = panel.getAttribute("data-status-url");
  var labels = { not_started: "Not started", in_progress: "In progress", solved: "Solved" };

  function byId(id) { return document.getElementById(id); }
  function text(id, value) { var el = byId(id); if (el) { el.textContent = value; } }
  function when(value) {
    return value ? String(value).replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC") : "—";
  }
  function cap(value) { return value ? value.charAt(0).toUpperCase() + value.slice(1) : "—"; }
  function result(kind, title, body) {
    var el = byId("check-result");
    if (!el) { return; }
    el.className = "result " + kind;
    el.textContent = "";
    var t = document.createElement("span"); t.className = "result-title"; t.textContent = title;
    el.appendChild(t); el.appendChild(document.createTextNode(body));
  }

  function render(data) {
    var badge = byId("progress-badge");
    var st = data.progress_status;
    if (badge && labels[st]) { badge.className = "badge b-" + st; badge.textContent = labels[st]; }
    if (data.solved_at) {
      var solvedAt = byId("solved-at");
      if (solvedAt) { solvedAt.textContent = "Solved " + when(data.solved_at); solvedAt.classList.remove("hidden"); }
    }
    var env = byId("env-state");
    if (env) {
      env.textContent = !data.validator_online
        ? "Not running: the validator did not answer. Start the range with ./nexaflow up."
        : (data.worker_online ? "Running the " + (data.mode || "unknown") + " implementation."
          : "Not running: the lab worker did not answer. Check ./nexaflow status.");
    }
    var sub = data.submissions || {};
    if (!data.validator_online) {
      result("err", "Not running", data.error || "The validator did not answer.");
    } else if (data.solved || st === "solved") {
      result("ok", "Lab solved", "Now switch to the patched build and replay your payload: it should fail while the feature keeps working.");
    } else if (data.solve_cleared) {
      result("info", "Solve cleared", "You cleared this solve from your progress. Reset the lab to solve it again with new values.");
    } else if (!data.worker_online) {
      result("err", "Worker offline", data.error || "The lab worker did not answer.");
    } else if (data.mode === "secure") {
      result("info", "Patched build running", "Completion is not recorded against the secure implementation.");
    } else if (sub.designated && !sub.engine) {
      result("info", "One step left", "The server computed the value. Now name the template engine below.");
    } else {
      result("fail", "Not solved yet", "No completion evidence yet. Make the worker do what the objective asks.");
    }
    var log = byId("check-log");
    if (log) {
      var lines = (data.evidence || []).slice(-4).map(function (e) { return when(e.at) + "  " + (e.summary || "Evidence"); });
      log.textContent = lines.join("\n");
      log.classList.toggle("hidden", lines.length === 0);
    }
    var list = byId("check-activity");
    if (list) {
      list.textContent = "";
      (data.activity || []).forEach(function (a) {
        var li = document.createElement("li");
        var t = document.createElement("span"); t.className = "num"; t.textContent = when(a.at) + " ";
        var op = document.createElement("code"); op.textContent = a.operation || "";
        var out = document.createElement("span"); out.className = "outcome-" + (a.outcome || "no-effect");
        out.textContent = " " + (a.outcome || "");
        li.appendChild(t); li.appendChild(op); li.appendChild(out);
        list.appendChild(li);
      });
      list.classList.toggle("hidden", !(data.activity || []).length);
    }
    text("lab-mode", cap(data.mode));
    text("lab-ops", (data.observations === null || data.observations === undefined ? "—" : String(data.observations)) + " since reset");
    text("lab-reset", when(data.last_reset_at));
  }

  function poll() {
    if (document.hidden) { return; }
    fetch(url, { headers: { "Accept": "application/json" }, cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) { if (data) { render(data); } })
      .catch(function () { /* transient; the next tick retries */ });
  }
  setInterval(poll, 3000);
  document.addEventListener("visibilitychange", poll);
})();
