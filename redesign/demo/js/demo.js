(function () {
"use strict";
var $ = function (s, r) { return (r || document).querySelector(s); };
var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
var root = document.documentElement;

/* ── design page: every accent and every type pairing, shown on real UI ── */
var ACCENTS = [
  ["crimson", "Crimson", "Arbiter's oxblood heritage turned into light, with a warm amber core.", "#ffb35c", "#ff2d4a"],
  ["ember", "Ember", "Hotter and more energetic. Reads as a live event.", "#ffe08a", "#ff6a00"],
  ["violet", "Ultraviolet", "Cool and technical, close to Linear and Shopify Editions.", "#4fe3ff", "#5b4bff"],
  ["gold", "Heritage gold", "The old Arbiter gold, made precise. Trophy-like, ceremonial.", "#fff0b3", "#d99a1e"],
  ["mono", "Mono", "Pure Vercel. Black, white and silver light; status colours carry the meaning.", "#ffffff", "#9a9aa4"]
];
function miniRow(n, name, team, score, up) {
  return '<div class="spot mrow"><span class="mnum">' + n + '</span><div class="tm"><div class="n"><b>' + name + '</b><span>' + team + '</span>' +
    (up ? '<span class="delta up">Arbiter #4 → #1</span>' : '<span class="delta">Arbiter #2</span>') + '</div>' +
    '<div class="tags"><span class="chip a"><i></i>Arbiter\'s pick</span><span class="chip ok"><i></i>Works</span></div></div><span class="arc">' + arcSvg(score) + '</span></div>' +
    '<div class="dots mdots">' + [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(function (s) { return '<button tabindex="-1" aria-pressed="' + (s === 7) + '"' + (s === 6 ? ' class="ai"' : "") + '>' + s + '</button>'; }).join("") + '</div>';
}
function arcSvg(v) { var r = 22, c = 2 * Math.PI * r; return '<svg viewBox="0 0 54 54"><circle class="bg" cx="27" cy="27" r="22" fill="none" stroke-width="3"/><circle class="fg" cx="27" cy="27" r="22" fill="none" stroke-width="3.2" stroke-linecap="round" stroke-dasharray="' + c.toFixed(1) + '" stroke-dashoffset="' + (c * (1 - v / 100)).toFixed(1) + '"/></svg><b>' + v + '</b>'; }
$("#acmp").innerHTML = ACCENTS.map(function (x) {
  return '<div class="aband" data-accent="' + x[0] + '">' +
    '<div class="ainfo"><span class="sw2" style="background:linear-gradient(135deg,' + x[3] + ',' + x[4] + ')"></span><b>' + x[1] + '</b><p>' + x[2] + '</p><button class="btn sm" data-acc="' + x[0] + '">Use ' + x[1] + '</button></div>' +
    '<div class="stage mstage" data-theme="dark" data-accent="' + x[0] + '"><div class="beams" aria-hidden="true"><i style="--x:44%; --w:60px; --t:13s"></i><i style="--x:56%; --w:100px; --t:17s; --dl:-4s"></i><i style="--x:68%; --w:70px; --t:15s; --dl:-8s; --o:.8"></i><i style="--x:80%; --w:90px; --t:19s; --dl:-2s; --o:.6"></i></div>' +
      '<div class="lbl"><b>§ 01</b> &nbsp;Up next</div><div class="mh">QueueLess<br><span class="serif">Your order decides.</span></div>' +
      '<div class="segs" style="--n:8"><i class="done"></i><i class="done"></i><i class="done"></i><i class="next"></i><i></i><i></i><i></i><i></i></div><button class="btn hot sm" tabindex="-1">Start scoring <span class="arr">→</span></button></div>' +
    '<div class="pv" data-theme="dark" data-accent="' + x[0] + '"><div class="lbl">Dark</div>' + miniRow("01", "GateHub", "TechGates Trio", 71, true) + '</div>' +
    '<div class="pv" data-theme="light" data-accent="' + x[0] + '"><div class="lbl">Light</div>' + miniRow("01", "GateHub", "TechGates Trio", 71, true) + '</div></div>';
}).join("");
var FONTS = [
  ["geist", "Geist + Instrument Serif", "Vercel's grotesk with an elegant editorial italic. Sharpest at small sizes; the most \"premium tool\".", "Geist", "Instrument Serif"],
  ["inter", "Inter Tight + Fraunces", "Linear's workhorse, tightened, with a soft, characterful serif. Warmer and friendlier.", "Inter Tight", "Fraunces"],
  ["space", "Space Grotesk + Newsreader", "A quirkier, more technical sans with a newspaper serif. The most distinctive, a little less calm.", "Space Grotesk", "Newsreader"]
];
$("#fcmp").innerHTML = FONTS.map(function (f) {
  return '<div class="spot fcard" data-font="' + f[0] + '">' +
    '<div class="fhead"><div><div class="lbl">' + f[3] + ' · ' + f[4] + '</div><b class="fname">' + f[1] + '</b></div><button class="btn sm" data-fnt="' + f[0] + '">Use this</button></div>' +
    '<div class="fspec">Aa<span class="serif">Aa</span></div>' +
    '<div class="fword"><span>Arbiter</span><span class="faint">wordmark in this sans</span></div>' +
    '<div class="fh1">StudyBuddy</div>' +
    '<div class="fser serif">Useful, but the wrong project.</div>' +
    '<p class="fbody">The submission describes StudyBuddy, a tool that turns lecture notes into quizzes before exams. The repository the team linked is GateHub, a separate study website.</p>' +
    '<div class="fnums"><span><b>82</b>/100</span><span>#4 → #1</span><span>3 of 8 scored</span></div>' +
    '<div class="fui"><button class="btn hot sm" tabindex="-1">Save &amp; next <span class="arr">→</span></button><span class="chip ok"><i></i>Works</span><span class="chip warn"><i></i>Weigh it</span></div>' +
    '<div class="frank"><span class="serif">01</span><span class="serif">02</span><span class="serif">03</span></div></div>';
}).join("");
$("#aseg").innerHTML = ACCENTS.map(function (x) { return '<button class="dot" data-a="' + x[0] + '" aria-label="' + x[1] + '"><i style="background:linear-gradient(135deg,' + x[3] + ',' + x[4] + ')"></i></button>'; }).join("");
function setFont(f) { root.dataset.font = f; pressed("#fseg button", function (b) { return b.dataset.f === f; }); pressed("[data-fnt]", function (b) { return b.dataset.fnt === f; }); $$("[data-fnt]").forEach(function (b) { b.textContent = b.dataset.fnt === f ? "✓ In use" : "Use this"; }); }
document.addEventListener("click", function (e) { var b = e.target.closest("[data-f], [data-fnt]"); if (b) setFont(b.dataset.f || b.dataset.fnt); });

var Q = ["Does it work?", "Built during the event?", "Fits the brief?", "Quality of the build", "Do its claims hold up?", "Ready for real people?"];
var CRIT = [["It works", 25, "Works"], ["Fits the brief", 20, "Brief"], ["Technical quality", 20, "Tech"], ["Originality", 15, "Original"], ["Completeness and polish", 10, "Polish"], ["Presentation", 10, "Pitch"]];
var TEAMS = [
  {id:"campusride", name:"CampusRide", team:"Null Pointers", score:82, line:"Shared auto-rickshaw booking for campus routes; the live app works on phone and desktop.", pitch:"Campus rides, split three ways, booked in ten seconds.", flags:[],
   v:[["ok","Works","Opened on desktop and phone; booking flow completes."],["ok","Yes","All 61 commits fall inside the 48 hours."],["ok","On brief","Directly answers the campus-mobility track."],["ok","Clean, tested","42 tests pass in the build."],["ok","Yes","Live tracking and fare split both confirmed."],["warn","Almost","Sign-up needs a college email; no fallback."]]},
  {id:"medimap", name:"MediMap", team:"Stack Smashers", score:79, line:"Finds the nearest pharmacy with a medicine in stock, from shop-owner updates.", pitch:"The nearest shop that actually has your medicine.", flags:[],
   v:[["ok","Works","Search and map load in under two seconds."],["ok","Yes","Started at 10:04 on day one."],["ok","On brief","Health-access track."],["warn","Good, few tests","Three tests; the stock sync is untested."],["ok","Yes","Stock updates appear live."],["warn","Almost","Only seeded data for one city."]]},
  {id:"lablens", name:"LabLens", team:"Kernel Panic", score:74, line:"Reads lab-report photos and explains each value in plain language.", pitch:"Your blood report, explained like a friend would.", flags:["Paid API key in the code"],
   v:[["ok","Works","Upload and explanation work end to end."],["ok","Yes","Inside the event window."],["ok","On brief","Health-access track."],["warn","Mixed","An API key is committed to the repo."],["warn","Mostly","Handwritten reports fail."],["unk","Unknown","No privacy note for medical data."]]},
  {id:"gatehub", name:"GateHub", team:"TechGates Trio", score:71, line:"GATE CS past papers with timed mocks, worked answers and an offline mode.", pitch:"Every GATE CS paper, timed, explained, offline.", flags:[],
   v:[["ok","Works","Fast, works offline after the first visit."],["warn","Partly","Core built earlier; mocks added during the event."],["ok","On brief","Education track."],["ok","Solid","Well organised, careful with user input."],["ok","Yes","Offline caching confirmed."],["ok","Yes","Usable today by a real participant."]]},
  {id:"queueless", name:"QueueLess", team:"Async Await", score:66, line:"Canteen pre-ordering with pickup slots, so lunch queues disappear.", pitch:"Order lunch at 12:58, pick it up at 1:00.", flags:[],
   v:[["ok","Works","Ordering works; payments are mocked."],["ok","Yes","Inside the event window."],["ok","On brief","Campus-life track."],["warn","Rushed","Big last-hour commits, no tests."],["warn","Mostly","Slot limits are not enforced."],["warn","Almost","Needs real payments first."]]},
  {id:"farmpulse", name:"FarmPulse", team:"Root Access", score:63, line:"SMS crop-price alerts for farmers, in Kannada and English.", pitch:"Today's mandi price, by SMS, in Kannada.", flags:[],
   v:[["warn","Partly","The SMS part was shown only in a video."],["ok","Yes","Inside the event window."],["ok","On brief","Rural tech track."],["warn","Mixed","Prices are scraped from one site."],["warn","Mostly","Kannada alerts confirmed; voice not."],["unk","Unknown","Not tested with real phones."]]},
  {id:"echonotes", name:"EchoNotes", team:"Off By One", score:58, line:"Records a lecture and gives a searchable transcript with timestamps.", pitch:"Search your lecture like you search your inbox.", flags:["Demo video missing"],
   v:[["warn","Partly","Upload works; live recording fails."],["ok","Yes","Inside the event window."],["warn","Loosely","Close to the education track."],["warn","Basic","One large file, no tests."],["bad","No","Claimed summaries are not in the code."],["unk","Unknown","No demo video."]]},
  {id:"studybuddy", name:"StudyBuddy", team:"Byte Bandits", score:48, line:"Pitched as lecture-notes-to-quizzes; the code reviewed is a different product, GateHub.", pitch:"Pitched as notes into quizzes. The code tells another story.", flags:["Built before the event?","Claim doesn't match code"],
   v:[["bad","Not shown","The submitted web address could not be found from a desktop or a phone, so the live app could not be used."],["bad","No, predates it","All 14 saved changes are dated 14 November, thirteen days before the event opened."],["warn","Wrong project","GateHub is a real study tool, but not the notes-to-quiz product the team described."],["warn","Solid, no tests","Well organised and careful with input, but no automated tests and no build."],["warn","Mostly no","The notes-to-quiz feature and the React and Firebase stack were not found."],["unk","Unknown","Nothing could be seen running, so real-world use can't be judged."]]}
];
var byId = {}; TEAMS.forEach(function (t, i) { t.ai = i + 1; byId[t.id] = t; });
var order = TEAMS.map(function (t) { return t.id; });
var moves = [], scored = {campusride:1, medimap:1, lablens:1}, mine = {}, undoSnap = null, current = "studybuddy", lastMoved = null;
moveTo("queueless", 3, "Judge Two", "11:42", true);

/* ── look ── */
function pressed(sel, fn) { $$(sel).forEach(function (b) { b.setAttribute("aria-pressed", fn(b) ? "true" : "false"); }); }
function setTheme(t) {
  var go = function () { root.dataset.theme = t; localStorage.setItem("arb-theme", t); $$(".tt-ic").forEach(function (u) { u.setAttribute("href", t === "dark" ? "#i-sun" : "#i-moon"); }); };
  if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(go); else go();
}
$$("[data-tt]").forEach(function (b) { b.addEventListener("click", function () { setTheme(root.dataset.theme === "dark" ? "light" : "dark"); }); });
function setAcc(a) { root.dataset.accent = a; pressed("#aseg button", function (b) { return b.dataset.a === a; }); pressed("[data-acc]", function (b) { return b.dataset.acc === a; }); }
$$("#aseg button").forEach(function (b) { b.onclick = function () { setAcc(b.dataset.a); }; });
$$("[data-acc]").forEach(function (b) { b.onclick = function () { setAcc(b.dataset.acc); }; });
function setMark(m) { root.dataset.mark = m; $$(".mk-use").forEach(function (u) { u.setAttribute("href", "#m-" + m); }); pressed(".mk", function (b) { return b.dataset.m === m; }); }
var MARKS = [["a", "A · Wings, refined", "Today's emblem, redrawn: wings, the upright of judgement, a base."], ["b", "B · The balance A", "An A whose crossbar is a balance beam. Fair weighing, at a glance."], ["c", "C · The verdict tile", "An A with a tick for a crossbar, in a lit tile. Strongest as an app icon."]];
$("#marks").innerHTML = MARKS.map(function (m) {
  var u = '<svg viewBox="0 0 32 32"><use href="#m-' + m[0] + '"/></svg>';
  return '<button class="spot mk" data-m="' + m[0] + '"><div class="art">' + u + '</div><div class="info"><b>' + m[1] + '</b><p>' + m[2] + '</p>' +
    '<div class="sizes"><svg width="32" height="32"><use href="#m-' + m[0] + '"/></svg><svg width="20" height="20"><use href="#m-' + m[0] + '"/></svg><svg width="14" height="14"><use href="#m-' + m[0] + '"/></svg><span class="mono faint" style="font-size:11px">32 · 20 · 14 px</span></div></div></button>';
}).join("");
$$(".mk").forEach(function (b) { b.onclick = function () { setMark(b.dataset.m); }; });

/* spotlight follows the cursor */
document.addEventListener("pointermove", function (e) {
  var c = e.target.closest && e.target.closest(".spot"); if (!c) return;
  var r = c.getBoundingClientRect(); c.style.setProperty("--mx", (e.clientX - r.left) + "px"); c.style.setProperty("--my", (e.clientY - r.top) + "px");
});

function arc(v, big) {
  var r = 22, c = 2 * Math.PI * r;
  return '<svg viewBox="0 0 54 54"><circle class="bg" cx="27" cy="27" r="' + r + '" fill="none" stroke-width="3"/><circle class="fg" cx="27" cy="27" r="' + r + '" fill="none" stroke-width="3.2" stroke-linecap="round" stroke-dasharray="' + c.toFixed(1) + '" stroke-dashoffset="' + (c * (1 - v / 100)).toFixed(1) + '"/></svg><b>' + v + '</b>';
}
$$(".arc[data-v]").forEach(function (a) { a.innerHTML = arc(+a.dataset.v); });

/* ── views ── */
function show(v) {
  document.body.dataset.view = v;
  pressed("#vseg button", function (b) { return b.dataset.v === v; });
  $$(".rail a").forEach(function (a) { a.removeAttribute("aria-current"); });
  var n = $('.rail a[data-go="' + v + '"]'); if (n) n.setAttribute("aria-current", "page");
  if (v === "room") $("#crumbs").innerHTML = '<span>Critic Test Hackathon</span><span>/</span><b>Ranking</b>';
  if (v === "design") $("#crumbs").innerHTML = '<span>Arbiter</span><span>/</span><b>Design system</b>';
  if (v !== "team") $("#top-r").innerHTML = "";
  if (v === "team") renderTeam();
  window.scrollTo(0, 0);
  $$("#v-" + v + " .rv").forEach(function (el) { el.style.animation = "none"; void el.offsetWidth; el.style.animation = ""; });
  if (location.hash.slice(1) !== v) history.replaceState(null, "", "#" + v);
}
$$("#vseg button").forEach(function (b) { b.onclick = function () { show(b.dataset.v); }; });
$$("[data-go]").forEach(function (a) { a.addEventListener("click", function (e) { e.preventDefault(); show(a.dataset.go); }); });

/* ── ranking ── */
function rankOf(id) { return order.indexOf(id) + 1; }
function clock() { var d = new Date(); return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); }
function moveTo(id, to, who, when, quiet) {
  var from = rankOf(id); if (from === to) return;
  if (!quiet) undoSnap = {order: order.slice(), n: moves.length};
  order.splice(from - 1, 1); order.splice(to - 1, 0, id);
  moves.unshift({id: id, from: from, to: to, who: who || "You", when: when || clock()});
  lastMoved = id;
  if (!quiet) { render(); toast(byId[id].name + "  #" + from + " → #" + to); }
}
function delta(t) {
  var now = rankOf(t.id);
  if (now === t.ai) return '<span class="delta" title="Same place as Arbiter">Arbiter #' + t.ai + '</span>';
  return '<span class="delta ' + (now < t.ai ? "up" : "down") + '">Arbiter #' + t.ai + ' → #' + now + '</span>';
}
function pad(n) { return (n < 10 ? "0" : "") + n; }
function render() {
  $("#list").innerHTML = order.map(function (id, i) {
    var t = byId[id], done = scored[id], feat = i < 3;
    var tags = (t.ai === 1 ? '<span class="chip a"><i></i>Arbiter\'s pick</span>' : "") + t.flags.map(function (f) { return '<span class="chip bad"><i></i>' + f + '</span>'; }).join("");
    return '<li class="spot row' + (feat ? " feat" : "") + (id === lastMoved ? " landed" : "") + '" data-id="' + id + '">' +
      '<button class="grip" aria-label="Move ' + t.name + ', now place ' + (i + 1) + '. Press Space to pick up, then the arrow keys." aria-describedby="coach-txt"><svg width="10" height="16"><use href="#i-grip"/></svg><span class="gtip">Drag to reorder</span></button>' +
      '<span class="num">' + (feat ? pad(i + 1) : i + 1) + '</span>' +
      '<div class="tm"><div class="n"><b>' + t.name + '</b><span>' + t.team + '</span>' + delta(t) + '</div><div class="l">' + (feat ? t.line : t.line) + '</div>' + (tags ? '<div class="tags">' + tags + '</div>' : "") + '</div>' +
      '<span class="arc">' + arc(t.score) + '</span>' +
      '<div class="ra"><span class="st' + (done ? " done" : "") + '"><i></i>' + (done ? "Scored" : "To score") + '</span></div></li>';
  }).join("");
  lastMoved = null;
  var n = Object.keys(scored).length, next = order.filter(function (id) { return !scored[id]; })[0];
  $("#segs").style.setProperty("--n", order.length);
  $("#segs").innerHTML = order.map(function (id) { return '<i class="' + (scored[id] ? "done" : id === next ? "next" : "") + '" title="' + byId[id].name + '"></i>'; }).join("");
  $("#n-done").textContent = n; $("#n-all").textContent = order.length; $("#left-badge").textContent = order.length - n;
  $("#next-name").textContent = next ? byId[next].name : "All done.";
  $("#next-meta").innerHTML = next ? '<span>#' + rankOf(next) + ' · ' + byId[next].team + '</span><span class="arc" style="width:30px;height:30px">' + arc(byId[next].score) + '</span>' : "";
  $("#next-btn").onclick = function () { if (next) openTeam(next); };
  var mv = TEAMS.filter(function (t) { return rankOf(t.id) !== t.ai; }).length;
  $("#moved-n").innerHTML = "<i></i>" + mv + " moved";
  slope();
  $("#tl").innerHTML = moves.length ? moves.slice(0, 5).map(function (m) {
    var who = m.who === "You" ? "J1" : m.who.split(" ").map(function (w) { return w[0]; }).join("").replace("JT", "J2");
    return '<li><span class="av">' + who + '</span><div>' + (m.id ? '<b>' + byId[m.id].name + '</b> &nbsp;<span class="mono" style="font-size:12px">#' + m.from + ' → #' + m.to + '</span>' : "<b>Back to Arbiter's order</b>") + '<span class="when">' + m.who + ' · ' + m.when + '</span></div></li>';
  }).join("") : '<li><span class="av">A</span><div class="muted">No changes yet. Arbiter\'s order stands.</div></li>';
  ticker();
}
function slope() {
  var y = function (i) { return 18 + i * 30; }, s = "";
  s += '<text x="0" y="8">ARBITER</text><text x="300" y="8" text-anchor="end">NOW</text>';
  TEAMS.forEach(function (t) {
    var a = t.ai - 1, b = rankOf(t.id) - 1, cl = b < a ? "up" : b > a ? "down" : "";
    s += '<path class="draw ' + cl + '" d="M30 ' + y(a) + ' C100 ' + y(a) + ', 100 ' + y(b) + ', 170 ' + y(b) + '"/>';
    s += '<circle class="' + cl + '" cx="30" cy="' + y(a) + '" r="3"/><circle class="' + cl + '" cx="170" cy="' + y(b) + '" r="3"/>';
    s += '<text x="12" y="' + (y(a) + 4) + '">' + (a + 1) + '</text>';
    s += '<text class="nm" x="182" y="' + (y(b) + 4) + '" style="' + (cl ? "fill:var(--" + (cl === "up" ? "ok" : "bad") + ")" : "") + '">' + t.name + '</text>';
  });
  $("#slope").setAttribute("viewBox", "0 0 300 " + (y(order.length - 1) + 12));
  $("#slope").innerHTML = s;
}
function ticker() {
  var items = ["<span><em>●</em> LIVE · Critic Test Hackathon · judging closes <b>17:30</b></span>"];
  moves.slice(0, 4).forEach(function (m) { if (m.id) items.push("<span><b>" + m.who + "</b> moved <b>" + byId[m.id].name + "</b> #" + m.from + " → #" + m.to + " · " + m.when + "</span>"); });
  items.push("<span><b>3 judges</b> in the room</span>", "<span>Arbiter's pick: <b>" + TEAMS[0].name + "</b> · 82/100</span>", "<span><b>" + Object.keys(scored).length + " of 8</b> scored by you</span>");
  var h = items.join(""); $("#ticker").innerHTML = h + h;
}
$("#reset").onclick = function () {
  undoSnap = {order: order.slice(), n: moves.length};
  order = TEAMS.map(function (t) { return t.id; }); moves.unshift({id: "", who: "You", when: clock()});
  render(); toast("Back to Arbiter's order");
};
$("#undo").onclick = function () { if (!undoSnap) return; order = undoSnap.order; moves = moves.slice(moves.length - undoSnap.n); undoSnap = null; render(); $("#toast").classList.remove("on"); };
var tt;
function toast(m, noUndo) { $("#toast-txt").textContent = m; $("#undo").style.display = noUndo ? "none" : ""; $("#toast").classList.add("on"); clearTimeout(tt); tt = setTimeout(function () { $("#toast").classList.remove("on"); }, 5000); }

/* Drag-and-drop is the only way to reorder (no arrow buttons).
   Mouse: grab anywhere on the row; a 6px move starts the drag, a plain click on the name still opens the team.
   Touch: drag by the handle, so the rest of the row still scrolls the page.
   Keyboard (invisible, for accessibility): focus the handle, Space to pick up, arrow keys to move, Space to drop. */
var justDragged = false, lifted = null;
$("#list").addEventListener("click", function (e) {
  if (justDragged) return;
  var row = e.target.closest(".row"); if (!row) return;
  if (e.target.closest(".tm, .arc")) openTeam(row.dataset.id);
});
$("#list").addEventListener("pointerdown", function (e) {
  var row = e.target.closest(".row"); if (!row || e.button > 0) return;
  var grip = e.target.closest(".grip");
  if (e.pointerType !== "mouse" && !grip) return;
  if (grip) e.preventDefault();
  var list = $("#list"), y0 = e.clientY, startY = e.clientY, startIdx = rankOf(row.dataset.id), on = false;
  function mv(ev) {
    if (!on) { if (Math.abs(ev.clientY - y0) < 6) return; on = true; row.classList.add("dragging"); document.body.classList.add("is-dragging"); dismissCoach(); }
    ev.preventDefault();
    row.style.transform = "translateY(" + (ev.clientY - startY) + "px) scale(1.02) rotate(-.6deg)";
    var before = null, rows = $$(".row", list).filter(function (r) { return r !== row; });
    for (var i = 0; i < rows.length; i++) { var b = rows[i].getBoundingClientRect(); if (ev.clientY < b.top + b.height / 2) { before = rows[i]; break; } }
    if (before === row.nextElementSibling || (!before && !row.nextElementSibling)) return;
    var old = row.offsetTop; list.insertBefore(row, before); startY += row.offsetTop - old;
    row.style.transform = "translateY(" + (ev.clientY - startY) + "px) scale(1.02) rotate(-.6deg)";
  }
  function up() {
    window.removeEventListener("pointermove", mv); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up);
    if (!on) return;
    justDragged = true; setTimeout(function () { justDragged = false; }, 0);
    document.body.classList.remove("is-dragging"); row.classList.remove("dragging"); row.style.transform = "";
    var to = $$(".row", list).indexOf(row) + 1;
    if (to !== startIdx) moveTo(row.dataset.id, to); else render();
  }
  window.addEventListener("pointermove", mv, {passive: false}); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
});
$("#list").addEventListener("keydown", function (e) {
  var g = e.target.closest(".grip"); if (!g) return;
  var id = g.closest(".row").dataset.id, r = rankOf(id);
  if (e.key === " " || e.key === "Enter") {
    e.preventDefault(); lifted = lifted === id ? null : id;
    g.closest(".row").classList.toggle("lifted", lifted === id);
    toast(lifted ? byId[id].name + " picked up · use ↑ ↓, then Space to drop" : byId[id].name + " dropped at #" + r, true);
  } else if (lifted === id && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
    e.preventDefault(); var to = r + (e.key === "ArrowUp" ? -1 : 1);
    if (to < 1 || to > order.length) return;
    moveTo(id, to); var row = $('.row[data-id="' + id + '"]'); row.classList.add("lifted"); $(".grip", row).focus();
  }
});
/* make it obvious the ranking can be rearranged: a coach line, a one-time "lift" demo on row 2, a tooltip on the handle */
function dismissCoach() { var c = $("#coach"); if (c && !c.classList.contains("done")) { c.classList.add("done"); try { localStorage.setItem("arb-coach", "1"); } catch (x) {} } }
$("#coach-x").onclick = dismissCoach;
function nudge() {
  if (localStorage.getItem("arb-coach") || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var r = $$("#list .row")[1]; if (!r) return;
  setTimeout(function () { r.classList.add("nudge"); setTimeout(function () { r.classList.remove("nudge"); }, 2600); }, 900);
}

/* ── team page ── */
function openTeam(id) { current = id; show("team"); }
function aiGave(t, i) { if (t.id === "studybuddy") return [4, 5, 6, 5, 5, 3][i]; return Math.max(0, Math.min(10, Math.round(t.score / 10) + [0, 1, 1, 0, 0, -1][i])); }
function radarPts(vals, R) { return vals.map(function (v, i) { var a = -Math.PI / 2 + i * Math.PI / 3, r = R * (v || 0) / 10; return (130 + r * Math.cos(a)).toFixed(1) + "," + (120 + r * Math.sin(a)).toFixed(1); }).join(" "); }
function renderTeam() {
  var t = byId[current], pos = rankOf(t.id), prev = order[pos - 2], next = order[pos], sb = t.id === "studybuddy";
  var my = mine[t.id] || (mine[t.id] = {}), R = 86;
  $("#crumbs").innerHTML = '<a href="#room" data-back>Ranking</a><span>/</span><b>' + t.name + '</b>';
  $("[data-back]").onclick = function (e) { e.preventDefault(); show("room"); };
  $("#top-r").innerHTML = '<div class="tpnav"><button class="btn sm" id="pv"' + (prev ? "" : " disabled") + '><span class="kbd">k</span></button><span class="pos">' + pad(pos) + ' / ' + pad(order.length) + '</span><button class="btn sm" id="nx"' + (next ? "" : " disabled") + '><span class="kbd">j</span></button></div>';
  $("#pv").onclick = function () { if (prev) openTeam(prev); }; $("#nx").onclick = function () { if (next) openTeam(next); };
  var c = Math.PI * 95;
  var axes = "", rings = "";
  [0.33, 0.66, 1].forEach(function (k) { rings += '<polygon class="ax" points="' + radarPts([10, 10, 10, 10, 10, 10], R * k) + '"/>'; });
  CRIT.forEach(function (cr, i) { var a = -Math.PI / 2 + i * Math.PI / 3; axes += '<line class="ax" x1="130" y1="120" x2="' + (130 + R * Math.cos(a)).toFixed(1) + '" y2="' + (120 + R * Math.sin(a)).toFixed(1) + '"/><text x="' + (130 + (R + 18) * Math.cos(a)).toFixed(1) + '" y="' + (124 + (R + 14) * Math.sin(a)).toFixed(1) + '">' + cr[2].toUpperCase() + '</text>'; });
  var aiVals = CRIT.map(function (x, i) { return aiGave(t, i); });
  $("#team-page").innerHTML =
    '<div class="stage th">' +
      '<div class="beams" aria-hidden="true"><i style="--x:50%; --w:90px; --t:14s; --o:.6"></i><i style="--x:60%; --w:150px; --t:18s; --dl:-5s"></i><i style="--x:70%; --w:80px; --t:13s; --dl:-9s"></i><i style="--x:80%; --w:130px; --t:16s; --dl:-3s; --o:.6"></i></div><div class="grid-lines"></div>' +
      '<div><div class="lbl rv"><b>Team ' + pad(pos) + ' / ' + pad(order.length) + '</b> &nbsp;· ' + t.team + (sb ? " · Kavya Iyer" : "") + '</div>' +
        '<h1 class="rv" style="--d:1">' + t.name + '</h1><p class="pitch rv" style="--d:2">' + t.pitch + '</p>' +
        '<div class="links rv" style="--d:3"><a class="btn glass sm" href="#">Live site ↗</a><a class="btn glass sm" href="#">Code ↗</a><a class="btn glass sm" href="#">Demo video ↗</a>' + delta(t).replace('class="delta', 'style="align-self:center" class="delta') + '</div></div>' +
      '<div class="gauge rv" style="--d:2"><svg viewBox="0 0 230 130"><path class="g-bg" d="M20 120 A95 95 0 0 1 210 120" fill="none" stroke-width="10" stroke-linecap="round"/><path class="g-fg" id="gfg" d="M20 120 A95 95 0 0 1 210 120" fill="none" stroke-width="10" stroke-linecap="round" stroke-dasharray="' + c.toFixed(1) + '" stroke-dashoffset="' + c.toFixed(1) + '"/></svg>' +
        '<div class="v">' + t.score + '<small>/100</small></div><div class="cap">Arbiter\'s score · a recommendation</div></div>' +
    '</div>' +
    (sb ? '<div class="warnband rv" style="--d:3"><span class="lbl">⚠ Ask about this first</span><p>All 14 saved changes are dated 14 November, thirteen days before the event opened on 27 November. Arbiter\'s place and score assume the team can explain it.</p></div>' : "") +
    '<div class="tp"><div>' +
      '<div class="sechead" style="margin-top:28px"><div><div class="lbl"><b>§ 01</b> &nbsp;The verdict</div><h2 style="margin-top:12px">Six questions, <span class="g">six straight answers.</span></h2></div></div>' +
      '<div class="vgrid">' + t.v.map(function (v, i) { return '<div class="spot vt ' + v[0] + ' rv" style="--d:' + i + '"><span class="bar"></span><div class="top2"><span class="mono faint" style="font-size:11px">' + pad(i + 1) + '</span><span class="chip ' + (v[0] === "unk" ? "" : v[0]) + '"><i></i>' + (v[0] === "ok" ? "Good" : v[0] === "warn" ? "Weigh it" : v[0] === "bad" ? "Problem" : "Unknown") + '</span></div><div class="q">' + Q[i] + '</div><div class="ans">' + v[1] + '</div><p>' + v[2] + '</p></div>'; }).join("") + '</div>' +
      '<div class="secs">' +
        '<details class="sec" open><summary><span class="no">02</span><h3>Overview <span class="serif">two minutes</span></h3><span class="pm">+</span></summary><div class="prose">' +
          (sb ? '<p class="lead">A well-built study site, entered under someone else\'s pitch.</p><p>The submission describes StudyBuddy, a tool that turns lecture notes into quizzes before exams. The repository the team linked is GateHub, a separate study website for the GATE CS exam, written and dated before the hackathon by people other than the submitting member.</p><p>The strongest point is the quality of the GateHub code: organised, fast, offline-ready and careful with user input. The biggest open question is which project the team actually entered, and whether any work was done during the 48 hours.</p>'
              : '<p class="lead">' + t.pitch + '</p><p>' + t.line + ' Arbiter opened the app, read the code and checked the history; the six verdicts above summarise what it found. The full findings list every check with its evidence.</p>') + '</div></details>' +
        '<details class="sec"><summary><span class="no">03</span><h3>Strengths &amp; what to weigh</h3><span class="pm">+</span></summary><div class="two">' +
          '<div class="spot"><span class="chip ok"><i></i>Strengths</span><ul><li>Substantial, well organised code with clear parts.</li><li>Thoughtful offline setup with separate caching rules.</li><li>User input is cleaned before it is shown.</li></ul></div>' +
          '<div class="spot w"><span class="chip warn"><i></i>What to weigh</span><ul><li>The pitch and the repository describe different products.</li><li>The live address did not open.</li><li>No automated tests; no build could run.</li></ul></div></div></details>' +
        '<details class="sec"><summary><span class="no">04</span><h3>Ask at the demo <span class="serif">15 questions</span></h3><span class="pm">+</span></summary><ul class="qs">' +
          '<li><span class="qn">1</span><div><b>Which project did you build this weekend?</b><div class="good">Strong answer: names the exact commits made after 27 Nov.</div></div><button class="btn sm">+ My list</button></li>' +
          '<li><span class="qn">2</span><div><b>Show the notes-to-quiz feature running.</b><div class="good">Strong answer: a live upload that produces ten questions.</div></div><button class="btn sm">+ My list</button></li>' +
          '<li><span class="qn">3</span><div><b>Why is there no automated test?</b><div class="good">Strong answer: a clear plan and what they would test first.</div></div><button class="btn sm">+ My list</button></li></ul></details>' +
        '<details class="sec"><summary><span class="no">05</span><h3>How it works</h3><span class="pm">+</span></summary><div class="prose"><p>Architecture diagram, stack and data flow, collapsed until needed.</p></div></details>' +
        '<details class="sec"><summary><span class="no">06</span><h3>Full findings <span class="serif">every check, with evidence</span></h3><span class="pm">+</span></summary><div class="prose"><p>The complete report, unchanged, for judges who want every detail.</p></div></details>' +
      '</div></div>' +
      '<aside class="spot score" id="score"><div class="head"><div class="lbl"><b>FIG 3.1</b> &nbsp;Your scores</div><span class="chip a" id="sc-n"><i></i>0 of 6</span></div>' +
        '<svg class="radar" viewBox="0 0 260 245">' + rings + axes + '<polygon class="ai" points="' + radarPts(aiVals, R) + '"/><polygon class="me" id="rme" points="' + radarPts([0, 0, 0, 0, 0, 0], R) + '"/></svg>' +
        '<div class="legend"><span><i></i>You</span><span><i class="d"></i>Arbiter</span></div>' +
        CRIT.map(function (cr, i) { var ai = aiVals[i], b = ""; for (var s = 0; s <= 10; s++) b += '<button data-c="' + i + '" data-s="' + s + '" class="' + (s === ai ? "ai" : "") + '" aria-pressed="' + (my[i] === s) + '" aria-label="' + cr[0] + " " + s + '">' + s + '</button>'; return '<div class="crit"><div class="h">' + cr[0] + '<span>×' + cr[1] + ' · Arbiter ' + ai + '</span></div><div class="dots">' + b + '</div></div>'; }).join("") +
        '<div class="tot"><span class="muted" style="font-size:13px">Your total</span><b id="sc-t">—</b></div>' +
        '<input class="note" placeholder="A note (optional)">' +
        '<div style="display:flex; gap:8px; margin-top:12px"><button class="btn" id="sv" style="flex:1; justify-content:center">Save</button><button class="btn hot" id="svn" style="flex:1.6; justify-content:center">Save &amp; next <span class="arr">→</span></button></div>' +
      '</aside></div>';
  requestAnimationFrame(function () { requestAnimationFrame(function () { $("#gfg").style.strokeDashoffset = (c * (1 - t.score / 100)).toFixed(1); }); });
  function upd() {
    var n = 0, sum = 0; CRIT.forEach(function (cr, i) { if (my[i] != null) { n++; sum += my[i] * cr[1] / 10; } });
    $("#sc-n").innerHTML = "<i></i>" + n + " of 6"; $("#sc-t").innerHTML = n ? Math.round(sum) + "<small>/100</small>" : "—";
    $("#rme").setAttribute("points", radarPts(CRIT.map(function (x, i) { return my[i]; }), R));
  }
  $$("#score .dots button").forEach(function (b) { b.onclick = function () { var ci = +b.dataset.c; my[ci] = +b.dataset.s; pressed('#score .dots button[data-c="' + ci + '"]', function (x) { return +x.dataset.s === my[ci]; }); upd(); }; });
  upd();
  function save(go) {
    if (Object.keys(my).length) scored[t.id] = 1;
    render(); toast("Scores saved · " + t.name, true);
    var nx = order.filter(function (id) { return !scored[id]; })[0];
    if (go) { if (nx) openTeam(nx); else show("room"); }
  }
  $("#sv").onclick = function () { save(false); }; $("#svn").onclick = function () { save(true); };
}

/* ── ⌘K ── */
var sel = 0;
function items() { var q = $("#pl-in").value.toLowerCase(); return order.filter(function (id) { return (byId[id].name + " " + byId[id].team).toLowerCase().indexOf(q) > -1; }); }
function plRender() { var it = items(); sel = Math.min(sel, Math.max(0, it.length - 1));
  $("#pl-list").innerHTML = it.map(function (id, i) { var t = byId[id]; return '<li data-id="' + id + '" role="option" aria-selected="' + (i === sel) + '"><span class="mini">' + pad(rankOf(id)) + '</span><b>' + t.name + '</b><span class="faint">' + t.team + '</span><span class="r">' + t.score + ' · ' + (scored[id] ? "scored" : "to score") + '</span></li>'; }).join("") || '<li class="faint">No team matches.</li>'; }
function openPl() { $("#pl").classList.add("on"); $("#pl-in").value = ""; sel = 0; plRender(); $("#pl-in").focus(); }
function closePl() { $("#pl").classList.remove("on"); }
$$("[data-pal]").forEach(function (b) { b.onclick = openPl; });
$("#pl-in").addEventListener("input", function () { sel = 0; plRender(); });
$("#pl").addEventListener("click", function (e) { var li = e.target.closest("li[data-id]"); if (li) { closePl(); openTeam(li.dataset.id); } else if (e.target === $("#pl")) closePl(); });
$("#pl-in").addEventListener("keydown", function (e) { var it = items();
  if (e.key === "ArrowDown") { sel = Math.min(it.length - 1, sel + 1); plRender(); e.preventDefault(); }
  if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); plRender(); e.preventDefault(); }
  if (e.key === "Enter" && it[sel]) { closePl(); openTeam(it[sel]); } });
var kf = -1;
document.addEventListener("keydown", function (e) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); return openPl(); }
  if (e.key === "Escape") return closePl();
  if (/INPUT|TEXTAREA/.test(document.activeElement.tagName) || $("#pl").classList.contains("on")) return;
  var v = document.body.dataset.view;
  if (v === "team" && (e.key === "j" || e.key === "k")) { var p = rankOf(current) + (e.key === "j" ? 1 : -1); if (order[p - 1]) openTeam(order[p - 1]); return; }
  if (v === "room" && /^(j|k|Enter)$/.test(e.key)) { var rows = $$("#list .row");
    if (e.key === "Enter" && rows[kf]) return openTeam(rows[kf].dataset.id);
    kf = Math.max(0, Math.min(rows.length - 1, kf + (e.key === "j" ? 1 : -1)));
    rows.forEach(function (r, i) { r.classList.toggle("kf", i === kf); }); rows[kf].scrollIntoView({block: "nearest", behavior: "smooth"}); }
});

/* ── start ── */
$$(".tt-ic").forEach(function (u) { u.setAttribute("href", root.dataset.theme === "dark" ? "#i-sun" : "#i-moon"); });
setAcc(root.dataset.accent); setFont(root.dataset.font); setMark(root.dataset.mark); render();
if (localStorage.getItem("arb-coach")) $("#coach").classList.add("done"); nudge();
var h = location.hash.slice(1); show(["design", "room", "team"].indexOf(h) > -1 ? h : "room");
window.addEventListener("hashchange", function () { var x = location.hash.slice(1); if (x !== document.body.dataset.view && ["design", "room", "team"].indexOf(x) > -1) show(x); });
})();
