/* The judging room's ranking: ▲ ▼ arrows on every team move it one place (boss, 1 Dec: arrows, not drag-and-drop; faster).
   A click moves the row at once and saves in the background (fetch + X-CSRF-Token). Saves go out one at a time, in order, and
   the page follows the server's order once the last one is answered (if someone else moved a team meanwhile, theirs is kept).
   Undo = one more honest move back. j / k walk the rows, Enter opens. */
(function () {
  "use strict";
  var list = document.getElementById("rk-list");
  if (!list) return;
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  var canMove = list.classList.contains("can-move");
  var url = list.dataset.moveUrl, csrf = list.dataset.csrf;
  var rows = function () { return $$(".rk-row", list); };
  var rankOf = function (row) { return rows().indexOf(row) + 1; };
  var nameOf = function (row) { return row.dataset.name; };
  var pending = 0, chain = Promise.resolve();

  /* ── draw: numbers, "Arbiter #5 → #1", the arrows at the ends, the slope chart and the moved count ── */
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function redraw(landed) {
    var moved = 0, all = rows(), n = all.length;
    all.forEach(function (row, i) {
      var r = i + 1, ai = +row.dataset.ai || 0, feat = r <= 3;
      row.classList.toggle("feat", feat);
      $(".rk-num", row).textContent = feat ? pad(r) : r;
      var d = $(".delta", row);
      if (ai) {
        if (!d) { d = document.createElement("span"); $(".rk-n", row).appendChild(d); }
        d.className = "delta" + (ai === r ? "" : r < ai ? " up" : " down");
        d.textContent = ai === r ? "Arbiter #" + ai : "Arbiter #" + ai + " → #" + r;
        if (ai !== r) moved++;
      }
      var up = $(".rk-up", row), dn = $(".rk-down", row);
      if (up) { up.disabled = r === 1; up.setAttribute("aria-label", "Move " + nameOf(row) + " up to place " + (r - 1)); }
      if (dn) { dn.disabled = r === n; dn.setAttribute("aria-label", "Move " + nameOf(row) + " down to place " + (r + 1)); }
      if (row === landed) { row.classList.remove("landed"); void row.offsetWidth; row.classList.add("landed"); }
    });
    var c = $("#moved-n"); if (c) c.innerHTML = "<i></i>" + moved + " moved";
    var reset = $('#reset-form button, [form="reset-form"]'); if (reset) reset.disabled = !moved;
    slope();
  }
  function slope() {
    var svg = $("#slope"); if (!svg) return;
    var all = rows(), n = Math.min(all.length, 12), y = function (i) { return 18 + Math.min(i, n - 1) * 30; };
    var NS = "http://www.w3.org/2000/svg", frag = document.createDocumentFragment();
    var el = function (tag, attrs, text) { var e = document.createElementNS(NS, tag); for (var k in attrs) e.setAttribute(k, attrs[k]); if (text) e.textContent = text; frag.appendChild(e); };
    el("text", { x: 0, y: 8 }, "ARBITER"); el("text", { x: 300, y: 8, "text-anchor": "end" }, "NOW");
    all.forEach(function (row, i) {
      var a = (+row.dataset.ai || i + 1) - 1, b = i, cl = b < a ? "up" : b > a ? "down" : "";
      if (a >= n && b >= n) return;
      el("path", { "class": cl, d: "M30 " + y(a) + " C100 " + y(a) + ", 100 " + y(b) + ", 170 " + y(b) });
      el("circle", { "class": cl, cx: 30, cy: y(a), r: 3 }); el("circle", { "class": cl, cx: 170, cy: y(b), r: 3 });
      if (a < n) el("text", { x: 12, y: y(a) + 4 }, String(a + 1));
      if (b < n) { var nm = nameOf(row); el("text", { "class": "nm " + cl, x: 182, y: y(b) + 4 }, nm.length > 18 ? nm.slice(0, 17) + "…" : nm); }
    });
    svg.textContent = ""; svg.appendChild(frag);
  }
  function timeline(moves) {
    var tl = $("#tl"); if (!tl || !moves) return;
    tl.textContent = "";
    (moves.length ? moves.slice(0, 6) : [null]).forEach(function (m) {
      var li = document.createElement("li"), av = document.createElement("span"), div = document.createElement("div");
      av.className = "av";
      if (!m) { av.textContent = "A"; div.className = "muted"; div.textContent = "No changes yet. Arbiter's order stands."; }
      else {
        av.textContent = m.initials || "?"; av.title = m.who;
        var b = document.createElement("b");
        b.textContent = m.team_id ? m.team : (m.from === -1 ? "Ordered by the judges' scores" : "Back to Arbiter's order");
        div.appendChild(b);
        if (m.team_id) { var mv = document.createElement("span"); mv.className = "mv"; mv.textContent = " #" + m.from + " → #" + m.to; div.appendChild(mv); }
        var w = document.createElement("span"); w.className = "when"; w.textContent = m.who + " · " + m.role + " · " + m.at; div.appendChild(w);
      }
      li.appendChild(av); li.appendChild(div); tl.appendChild(li);
    });
  }

  /* ── save: optimistic, one at a time, then follow the server ── */
  function follow(order) {
    var byId = {}; rows().forEach(function (r) { byId[r.dataset.id] = r; });
    order.forEach(function (o) { var r = byId[o.id]; if (r) { r.dataset.ai = o.ai_rank || r.dataset.ai; list.appendChild(r); } });
  }
  function post(data, done) {
    pending++;
    chain = chain.then(function () {
      return fetch(url, { method: "POST", body: new URLSearchParams(data), credentials: "same-origin",
                          headers: { "X-CSRF-Token": csrf, "Accept": "application/json" } })
        .then(function (r) { return r.json().catch(function () { return { ok: false, error: "The server did not answer." }; }); })
        .catch(function () { return { ok: false, error: "No connection. Your move was not saved." }; })
        .then(function (j) {
          pending--;
          if (!pending && j.order) { follow(j.order); redraw(); }      // only the last answer re-orders the list
          if (j.moves) timeline(j.moves);
          done(j);
        });
    });
  }
  function moveTo(row, to, from, quiet) {
    var id = row.dataset.id, name = nameOf(row);
    redraw(row);
    post({ team_id: id, to: to }, function (j) {
      if (!j.ok) { window.arbToast(j.error || "Not saved.", { error: true }); setTimeout(function () { location.reload(); }, 1200); return; }
      if (quiet || pending) return;
      window.arbToast(name + " → #" + j.to + " (was #" + from + ")", {
        undo: function () {                                       // undo = one more honest move, back to where it was
          var r = $('.rk-row[data-id="' + id + '"]'); if (!r) return;
          var others = rows().filter(function (o) { return o !== r; });
          list.insertBefore(r, others[from - 1] || null);
          moveTo(r, from, j.to, true); window.arbToast(name + " is back at #" + from, { status: "● undone" }); } });
    });
  }

  /* ── the arrows ── */
  list.addEventListener("click", function (e) {
    var b = e.target.closest(".rk-up, .rk-down"); if (!b || !canMove) return;
    e.preventDefault();
    var up = b.classList.contains("rk-up"), row = b.closest(".rk-row"), all = rows(), i = all.indexOf(row), from = i + 1;
    var to = up ? from - 1 : from + 1;
    if (to < 1 || to > all.length) return;
    if (up) list.insertBefore(row, all[i - 1]); else list.insertBefore(row, all[i + 1].nextSibling);
    dismissCoach();
    moveTo(row, to, from);
    var again = $(up ? ".rk-up" : ".rk-down", row);
    if (again && !again.disabled) again.focus();
  });

  /* ── keyboard: j / k walk the rows, Enter opens ── */
  var kf = -1;
  document.addEventListener("keydown", function (e) {
    var t = e.target; if (e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || $("#pal.on")) return;
    var all = rows();
    if (e.key === "j" || e.key === "k") {
      e.preventDefault();
      kf = Math.max(0, Math.min(all.length - 1, kf + (e.key === "j" ? 1 : -1)));
      all.forEach(function (r, i) { r.classList.toggle("kf", i === kf); });
      all[kf].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter" && kf >= 0 && !t.closest("a, button")) { location.href = $(".rk-tm", all[kf]).getAttribute("href"); }
  });

  /* ── reset without leaving the page ── */
  var reset = $("#reset-form");
  if (reset) reset.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!confirm("Go back to Arbiter's order? Every move stays in the history.")) return;
    post({ do: "reset" }, function (j) { window.arbToast(j.ok ? "Back to Arbiter's order" : (j.error || "Not saved."), { error: !j.ok }); });
  });

  /* ── make it obvious the order can change: the coach strip, and the arrows of row 2 glow once ── */
  var coach = $("#coach");
  function dismissCoach() { if (coach && !coach.classList.contains("done")) { coach.classList.add("done"); try { localStorage.setItem("arb-coach", "1"); } catch (x) {} } }
  var seen = false; try { seen = !!localStorage.getItem("arb-coach"); } catch (x) {}
  if (coach && seen) coach.classList.add("done");
  var x = $("#coach-x"); if (x) x.addEventListener("click", dismissCoach);
  if (canMove && !seen && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var second = rows()[1];
    if (second) setTimeout(function () { second.classList.add("nudge"); setTimeout(function () { second.classList.remove("nudge"); }, 2600); }, 700);
  }
  redraw();
})();
