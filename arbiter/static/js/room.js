/* The judging room's ranking: drag-and-drop is the only way to reorder (no arrow buttons).
   Mouse: grab anywhere on a row; a 6 px move starts the drag, a plain click on the name still opens the team.
   Touch: drag by the handle, so the rest of the row still scrolls the page.
   Keyboard (for accessibility): focus the handle, Space to pick up, ↑ ↓ to move, Space to drop. j / k walk the rows, ↵ opens.
   Each drop is saved at once (fetch + X-CSRF-Token) with an optimistic UI: the row moves now, the server answers with its order
   and the page follows the server's order (if someone else moved a team meanwhile, theirs is kept). Undo = another move back. */
(function () {
  "use strict";
  var list = document.getElementById("rk-list");
  if (!list) return;
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  var canDrag = list.classList.contains("can-drag");
  var url = list.dataset.moveUrl, csrf = list.dataset.csrf;
  var rows = function () { return $$(".rk-row", list); };
  var rankOf = function (row) { return rows().indexOf(row) + 1; };
  var nameOf = function (row) { return row.dataset.name; };
  var busy = false, justDragged = false, lifted = null;

  /* ── draw: numbers, "Arbiter #5 → #1", the big numerals of the top 3, the slope chart and the moved count ── */
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function redraw(landed) {
    var moved = 0;
    rows().forEach(function (row, i) {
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
      var g = $(".rk-grip", row);
      if (g) g.setAttribute("aria-label", "Move " + nameOf(row) + ", now place " + r + ". Press Space to pick up, then the arrow keys.");
      if (row === landed) { row.classList.remove("landed"); void row.offsetWidth; row.classList.add("landed"); }
    });
    var n = $("#moved-n"); if (n) n.innerHTML = "<i></i>" + moved + " moved";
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

  /* ── save: optimistic, then follow the server's order ── */
  function follow(order) {
    var byId = {}; rows().forEach(function (r) { byId[r.dataset.id] = r; });
    order.forEach(function (o) { var r = byId[o.id]; if (r) { r.dataset.ai = o.ai_rank || r.dataset.ai; list.appendChild(r); } });
  }
  function post(data, done) {
    var body = new URLSearchParams(data);
    busy = true;
    fetch(url, { method: "POST", body: body, credentials: "same-origin",
                 headers: { "X-CSRF-Token": csrf, "Accept": "application/json" } })
      .then(function (r) { return r.json().catch(function () { return { ok: false, error: "The server did not answer." }; }); })
      .then(function (j) {
        busy = false;
        if (j.order) follow(j.order);
        redraw(); timeline(j.moves);
        done(j);
      })
      .catch(function () { busy = false; done({ ok: false, error: "No connection. Your move was not saved." }); });
  }
  function moveTo(row, to, from, quiet) {
    var id = row.dataset.id, name = nameOf(row);
    redraw(row);
    post({ team_id: id, to: to }, function (j) {
      if (!j.ok) { window.arbToast(j.error || "Not saved.", { error: true }); location.reload(); return; }
      if (quiet) return;
      window.arbToast(name + " → #" + j.to + " (was #" + j.from + ")", {
        undo: function () {                                       // undo = one more honest move, back to where it was
          var r = $('.rk-row[data-id="' + id + '"]'); if (!r) return;
          var others = rows().filter(function (o) { return o !== r; });
          list.insertBefore(r, others[j.from - 1] || null);
          moveTo(r, j.from, j.to, true); window.arbToast(name + " is back at #" + j.from, { status: "● undone" }); } });
    });
  }

  /* ── mouse and touch ── */
  list.addEventListener("click", function (e) { if (justDragged) { e.preventDefault(); e.stopPropagation(); } }, true);
  // the team name is a link: without this the browser starts its own link drag, which cancels our pointer events
  list.addEventListener("dragstart", function (e) { e.preventDefault(); });
  if (canDrag) list.addEventListener("pointerdown", function (e) {
    var row = e.target.closest(".rk-row"); if (!row || e.button > 0 || busy) return;
    var grip = e.target.closest(".rk-grip");
    if (e.pointerType !== "mouse" && !grip) return;               // touch: only the handle drags, the row scrolls the page
    if (grip) e.preventDefault();
    var y0 = e.clientY, startY = e.clientY, from = rankOf(row), on = false;
    function mv(ev) {
      if (!on) { if (Math.abs(ev.clientY - y0) < 6) return; on = true; row.classList.add("dragging"); document.body.classList.add("is-dragging"); dismissCoach(); }
      ev.preventDefault();
      row.style.transform = "translateY(" + (ev.clientY - startY) + "px) scale(1.015)";
      var before = null, others = rows().filter(function (r) { return r !== row; });
      for (var i = 0; i < others.length; i++) { var b = others[i].getBoundingClientRect(); if (ev.clientY < b.top + b.height / 2) { before = others[i]; break; } }
      if (before === row.nextElementSibling || (!before && !row.nextElementSibling)) return;
      var old = row.offsetTop; list.insertBefore(row, before); startY += row.offsetTop - old;   // the row moved in the DOM: keep it under the cursor
      row.style.transform = "translateY(" + (ev.clientY - startY) + "px) scale(1.015)";
    }
    function up() {
      window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up);
      if (!on) return;
      justDragged = true; setTimeout(function () { justDragged = false; }, 0);
      document.body.classList.remove("is-dragging"); row.classList.remove("dragging"); row.style.transform = "";
      var to = rankOf(row);
      if (to !== from) moveTo(row, to, from); else redraw();
    }
    // listen on window: moving the row with insertBefore drops pointer capture
    window.addEventListener("pointermove", mv, { passive: false }); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
  });

  /* ── keyboard: Space picks up / drops, arrows move, j/k walk the rows, Enter opens ── */
  list.addEventListener("keydown", function (e) {
    var g = e.target.closest(".rk-grip"); if (!g || !canDrag) return;
    var row = g.closest(".rk-row");
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      if (lifted === row) { row.classList.remove("lifted"); lifted = null;
        if (+row.dataset.from !== rankOf(row)) moveTo(row, rankOf(row), +row.dataset.from); else window.arbToast(nameOf(row) + " stays at #" + rankOf(row), { status: "" }); }
      else { if (lifted) lifted.classList.remove("lifted"); lifted = row; row.dataset.from = rankOf(row); row.classList.add("lifted"); dismissCoach();
        window.arbToast(nameOf(row) + " picked up · ↑ ↓ to move, Space to drop", { status: "" }); }
    } else if (lifted === row && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      var all = rows(), i = all.indexOf(row);
      if (e.key === "ArrowUp" && i > 0) list.insertBefore(row, all[i - 1]);
      else if (e.key === "ArrowDown" && i < all.length - 1) list.insertBefore(row, all[i + 1].nextSibling);
      redraw(); g.focus();
    } else if (e.key === "Escape" && lifted === row) {
      var back = +row.dataset.from; row.classList.remove("lifted"); lifted = null;
      list.insertBefore(row, rows().filter(function (r) { return r !== row; })[back - 1] || null); redraw(); g.focus();
    }
  });
  var kf = -1;
  document.addEventListener("keydown", function (e) {
    var t = e.target; if (e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || $("#pal.on")) return;
    if (lifted) return;
    var all = rows();
    if (e.key === "j" || e.key === "k") {
      e.preventDefault();
      kf = Math.max(0, Math.min(all.length - 1, kf + (e.key === "j" ? 1 : -1)));
      all.forEach(function (r, i) { r.classList.toggle("kf", i === kf); });
      all[kf].scrollIntoView({ block: "nearest", behavior: "smooth" });
    } else if (e.key === "Enter" && kf >= 0 && !t.closest("a, button")) { location.href = $(".rk-tm", all[kf]).getAttribute("href"); }
  });

  /* ── reset without leaving the page ── */
  var reset = $("#reset-form");
  if (reset) reset.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!confirm("Go back to Arbiter's order? Every move stays in the history.")) return;
    post({ do: "reset" }, function (j) { window.arbToast(j.ok ? "Back to Arbiter's order" : (j.error || "Not saved."), { error: !j.ok }); });
  });

  /* ── make it obvious the order can change: the coach strip, and a one-time lift of row 2 ── */
  var coach = $("#coach");
  function dismissCoach() { if (coach && !coach.classList.contains("done")) { coach.classList.add("done"); try { localStorage.setItem("arb-coach", "1"); } catch (x) {} } }
  var seen = false; try { seen = !!localStorage.getItem("arb-coach"); } catch (x) {}
  if (coach && seen) coach.classList.add("done");
  var x = $("#coach-x"); if (x) x.addEventListener("click", dismissCoach);
  if (canDrag && !seen && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    var second = rows()[1];
    if (second) setTimeout(function () { second.classList.add("nudge"); setTimeout(function () { second.classList.remove("nudge"); }, 2600); }, 900);
  }
})();
