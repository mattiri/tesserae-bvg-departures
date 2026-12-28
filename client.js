// bvg_departures: live departures with delays for Berlin and Brandenburg (BVG).
//
// The body archetype changes with the cell size, because the shape of what
// is useful changes:
//
//   xs  .stat-body  the next departure: line badge and time, and under it a
//                   mark where the board is outdated or has something to say.
//   sm  .list-body  one row per line and direction, each with as many of its
//                   next times as fit, side by side.
//   md  .list-body  the same, on one line per row where the width allows.
//   lg  .list-body  the same, with more rows and more times in each.
//
// The "next" layout shows the next departure alone, big, at any size but xs
// (where it is all there is room for), with what leaves after it.
//
// Line colours are the official VBB signet colours, sent by server.py. They
// are part of the data's identity (the carve-out docs/widgets.md makes for
// team and brand colours), so they are the one place this widget paints a
// literal colour. Lateness uses the alert slot (accent-1), running early the
// positive one (accent-3). Times are wall-clock, not countdowns: an e-ink
// frame is still on the wall many minutes after it was drawn.

const MODE_PH = {
  tram: "ph-tram",
  subway: "ph-subway",
  suburban: "ph-train-simple",
  bus: "ph-bus",
  ferry: "ph-boat",
  regional: "ph-train-regional",
  express: "ph-train",
};

// Natural height of one list row in body ems, as the standard style draws
// it: the row's padding and a departure at --fs-lead.
const ROW_EM = 1.95;
const ROW_GAP_EM = 0.25;
// What a row on two lines adds: its departures on a line of their own, and
// a further line when the destination is too long even then.
const STACK_EM = 1.75;
const WRAP_EM = 1.25;
// A stop shown under the destination instead of beside the departures.
const STOP_LINE_EM = 0.95;
// Width of one departure in body ems: five digits at --fs-lead and the
// chip's padding. One with a delay is wider: it carries the delay and the
// planned time as well. The gap to the next one is a --space-2.
const TIME_EM = 3.7;
// What a delayed departure adds: its delay, and the time it was supposed to
// leave. A cancelled one shows the time and "cancelled".
const DELAY_TAG_EM = 1.7;
const PLANNED_EM = 2.45;
const CANCEL_TIME_EM = 7.4;
const TIME_GAP_EM = 0.5;
// Width of the line badge in body ems.
const BADGE_EM = 3.3;
// An average character of a destination, in body ems at --fw-semi. Text is
// measured where that is possible; this is the estimate for before, kept a
// little wide so that it never promises more room than there is.
const CHAR_EM = 0.58;
// How much of that a destination may be assumed to take where a wrong guess
// costs nothing (see planRow).
const WRAP_CHAR_SHARE = 0.86;
// How far the times may shrink to keep the number of departures asked for.
const TIME_SCALE_MIN = 0.7;
// A cell this flat is a strip: the lines are laid out side by side.
const STRIP_MAX_H = 170;
const STRIP_MIN_W = 300;

// server.py's messages are fixed English sentences. They double as stable
// ids, so a sentence it is known by is looked up here and translated.
const MESSAGE_KEY = {
  "Set a stop in the cell options.": "err_no_stop",
  "No stop with this name was found. Check the spelling or use the stop's number.": "err_unknown_stop",
  "No stop has this number.": "err_unknown_id",
  "This place is not a stop. Name a stop, or set a radius to show the stops around it.": "err_not_a_stop",
  "No stops were found within that radius.": "err_no_stops_nearby",
  "The BVG API is limiting requests right now. Try again in a minute.": "err_rate_limited",
  "The BVG API can't be reached right now.": "err_unreachable",
  "The BVG API sent an unexpected answer.": "err_bad_reply",
  "The BVG API is not responding right now. Try again later.": "err_down",
  "Some stops could not be loaded.": "note_some_failed",
  "None of these lines has a stop within that radius.": "err_no_stop_for_line",
  "At least one of these lines has no stop within that radius.": "note_line_not_in_radius",
  "Where the trains and buses are going could not be checked right now.": "note_trips_failed",
};

// The English words of a note, for the fallback of t(); the notes arrive as keys.
const NOTE_TEXT = Object.fromEntries(Object.entries(MESSAGE_KEY).map(([text, key]) => [key, text]));

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

// Only a literal #RRGGBB reaches a style attribute, so data can't smuggle
// extra declarations into the badge.
function hex(value) {
  return /^#[0-9A-Fa-f]{6}$/.test(String(value ?? "")) ? String(value) : "";
}

function iconClass(departure) {
  const name = String(departure?.icon ?? "");
  return /^ph-[a-z0-9-]+$/.test(name)
    ? name
    : (MODE_PH[departure?.product] ?? "ph-bus");
}

// Where it goes. "S Musterhain" on an S-Bahn row says the same without the
// "S": the badge already shows the kind of train. A bus to "Hauptplatz"
// keeps its "U", that is another network's station.
function destination(departure) {
  const dir = String(departure?.dir ?? "");
  if (departure?.product === "suburban") return dir.replace(/^(?:S\+U|S)\s+/, "");
  if (departure?.product === "subway") return dir.replace(/^(?:S\+U|U)\s+/, "");
  return dir;
}

// What a row calls its destination. Runs picked because their route calls at
// a station on the way ("S8 via Musterbrücke") may end anywhere, so they
// are listed under that station instead of under their terminus.
function label(departure, t) {
  if (departure?.via) return `${t("via", "via")} ${departure.via}`;
  return destination(departure);
}

// The line's signet: its colour, the vehicle's silhouette, the line's name.
function badge(departure, withIcon = true) {
  const colour = hex(departure.color);
  const background = colour || "var(--surface-sunken)";
  const foreground = colour ? hex(departure.text_color) || "var(--on-accent)" : "var(--text-primary)";
  return `<span class="bv-badge" style="background:${background};color:${foreground}">${
    withIcon ? `<i class="ph-bold ${iconClass(departure)}" aria-hidden="true"></i>` : ""
  }<b>${escapeHtml(departure.line || "?")}</b></span>`;
}

function isDelayed(departure) {
  return Number.isFinite(Number(departure.delay)) && Math.abs(Number(departure.delay)) >= 60;
}

// Lateness against the timetable. On time says nothing at all, rather than
// adding a tag to every departure.
function delayTag(departure) {
  if (!isDelayed(departure)) return "";
  const minutes = Math.max(1, Math.round(Math.abs(Number(departure.delay)) / 60));
  return Number(departure.delay) > 0
    ? `<em class="bv-d is-late">+${minutes}</em>`
    : `<em class="bv-d is-early">−${minutes}</em>`;
}

// The time the timetable had, struck through, once the prediction moved.
function plannedTime(departure) {
  return isDelayed(departure) && departure.p && departure.p !== departure.t
    ? `<s class="bv-p">${escapeHtml(departure.p)}</s>`
    : "";
}

// One departure as a time: the predicted clock time, how late it is, and
// the time it was supposed to leave. A cancelled run keeps its place on the
// board ("the 14:05 isn't coming" is worth saying) but is struck through.
function timeCell(departure, next = false, t = (_key, fallback) => fallback) {
  if (departure.cancel) {
    return `<span class="bv-t is-cancel"><b>${escapeHtml(departure.p || departure.t)}</b><em class="bv-x">${
      escapeHtml(t("cancelled", "cancelled"))}</em></span>`;
  }
  return `<span class="bv-t${next ? " is-next" : ""}"><b>${escapeHtml(departure.t)}</b>${delayTag(
    departure,
  )}${plannedTime(departure)}</span>`;
}

// Which stop a departure leaves from. Only shown when the board covers more
// than one station; with one stop it would repeat on every row. The board's
// own station carries no label, a stop found around an address says how far
// away it is, and a stop named in the cell is named without a distance.
function stopLabel(departure, show) {
  if (!show || !departure.stop) return "";
  // A stop named in the cell has no distance at all (null), which must not
  // count as "no distance to show, so no label" the way 0 m does.
  const metres = departure.distance === null || departure.distance === undefined ? NaN : Number(departure.distance);
  if (Number.isFinite(metres) && metres <= 0) return "";
  const distance = Number.isFinite(metres) && metres > 0 ? ` · ${Math.round(metres)} m` : "";
  return `<span class="bv-stop">${escapeHtml(departure.stop)}${distance}</span>`;
}

// What has to be read wherever the board is shown: that it is outdated (its
// times may have gone by), and what the server says about it, such as a stop
// that could not be loaded. They are drawn as marks of their own under the
// board, in a small cell, in a strip and in the fragments; where there is a
// title bar it says "outdated" beside the time.
// The server names a note by its own key; the widget's texts have theirs.
const NOTE_KEY = {
  SOME_STOPS_FAILED: "note_some_failed",
  LINE_NOT_IN_RADIUS: "note_line_not_in_radius",
  TRIPS_FAILED: "note_trips_failed",
};

// The notes as the widget's keys. A board from before the server sent keys
// carries one English text instead.
function noteKeys(data) {
  if (Array.isArray(data.notes)) {
    return data.notes.map((key) => NOTE_KEY[key]).filter(Boolean);
  }
  return data.note && MESSAGE_KEY[data.note] ? [MESSAGE_KEY[data.note]] : [];
}

function staleMark(t) {
  return `<span class="bv-mark is-stale"><i class="ph-bold ph-warning-circle"></i>${escapeHtml(t("outdated", "outdated"))}</span>`;
}

function noteMark(key, t) {
  return `<span class="bv-mark"><i class="ph-bold ph-info"></i>${escapeHtml(t(key, NOTE_TEXT[key] || key))}</span>`;
}

// The width of a mark in ems of its own font size: its words in the caption's
// bold type, the icon and the space between them.
function markEm(text) {
  return 0.5 * String(text).length + 1.8;
}

// The outdated mark alone: for a board with no departures, whose notes are
// its text already.
function staleBlock(data, t) {
  return data.stale ? `<div class="bv-marks">${staleMark(t)}</div>` : "";
}

// The marks in their order: the outdated one first, then the notes. A title
// bar that shows the time says "outdated" itself, so ``stale`` is false there.
function markList(data, t, stale = true) {
  const list = [];
  if (stale && data.stale) {
    const text = t("outdated", "outdated");
    list.push({ html: staleMark(t), em: markEm(text) });
  }
  for (const key of noteKeys(data)) {
    const text = t(key, NOTE_TEXT[key] || key);
    list.push({ html: noteMark(key, t), em: markEm(text) });
  }
  return list;
}

function marksBlock(data, t, stale = true) {
  const list = markList(data, t, stale);
  return list.length ? `<div class="bv-marks">${list.map((mark) => mark.html).join("")}</div>` : "";
}

// The next departure, big: what xs and sm are made of.
function heroBlock(first, rest, size, t, count = 3, marks = "") {
  const time = first.cancel
    ? `<s>${escapeHtml(first.p || first.t)}</s>`
    : `<b>${escapeHtml(first.t)}</b>${delayTag(first)}`;
  const cancelled = first.cancel
    ? `<em class="bv-x">${escapeHtml(t("cancelled", "cancelled"))}</em>`
    : "";
  // What leaves after it: the rest of the number asked for.
  const after = rest.filter((row) => row !== first).slice(0, Math.max(1, count - 1));
  const then = size === "xs" || !after.length
    ? ""
    : `<div class="bv-then">${escapeHtml(t("then", "then"))} ${after
        .map((row) => `<span>${row.cancel
          ? `<s>${escapeHtml(row.t)}</s>`
          : escapeHtml(row.t)} <span class="bv-line">${escapeHtml(row.line)}</span></span>`)
        .join('<span class="bv-sep">·</span>')}</div>`;
  return `
    <div class="bv-hero">
      <div class="bv-hero-main${isDelayed(first) ? " has-delay" : ""}">${badge(first, size !== "xs")}<span class="bv-hero-time">${time}</span></div>
      ${size === "xs" ? "" : `<div class="bv-hero-dir">${escapeHtml(label(first, t))}</div>`}
      ${cancelled}
      ${then}
      ${marks}
    </div>`;
}

function emptyBlock(text, icon = "ph-clock", colour = "var(--text-muted)", marks = "") {
  return `
    <div class="w-body stat-body">
      <div class="bv-hero">
        <i class="ph-bold ${icon} bv-hero-icon" style="color:${colour}"></i>
        <p class="u-muted bv-empty">${escapeHtml(text)}</p>
        ${marks}
      </div>
    </div>`;
}

// One row of the board: the badge, where it goes, and its departures. On
// two lines (``plan.stacked``) the departures have a line of their own, with
// the stop at their end (``plan.beside``) or under the destination.
function rowHtml(row, departures, plan, lead, showStop, t) {
  const where = stopLabel(row, showStop);
  const times = `<div class="bv-times" data-count="${departures.length}"${
    plan.scale < 1 ? ` style="--bv-time-scale:${plan.scale.toFixed(3)}"` : ""
  }>${departures.map((item, index) => timeCell(item, index === lead, t)).join("")}</div>`;
  const second = plan.stacked
    ? `<div class="bv-second">${times}${plan.beside ? where : ""}</div>`
    : times;
  return `
    <div class="list-row bv-row${plan.stacked ? " is-stacked" : ""}${plan.wrapped ? " is-wrapped" : ""}">
      ${badge(row)}
      <div class="bv-lead">
        <span class="bv-dir">${escapeHtml(label(row, t) || row.line)}</span>
        ${plan.stacked && plan.beside ? "" : where}
      </div>
      ${second}
    </div>`;
}

// One row per line and direction, with as many of its next departures as
// ``count`` asks for, side by side where the cell has the width.
function lineRows(groups, planFor, showStop, t) {
  return groups.map((list) => {
    const plan = planFor(list);
    // The next departure that can actually be caught leads the row; a
    // cancelled one keeps its place but not the highlight.
    const lead = Math.max(0, list.findIndex((row) => !row.cancel));
    return rowHtml(list[0], list.slice(0, plan.number), plan, lead, showStop, t);
  }).join("");
}

// Departures in the order they leave, as a station board lists them.
function timeRows(rows, planFor, showStop, t) {
  return rows.map((row, index) => {
    const plan = planFor([row]);
    return rowHtml(row, [row], plan, index === 0 ? 0 : -1, showStop, t);
  }).join("");
}

function moreText(hidden, t) {
  return String(t("more", "+{n} more")).replace("{n}", String(hidden));
}

// The shell's font size and padding, as spectra-widgets.css works them out
// for a cell: --w-font-base is clamp(14px, 7cqmin, 28px), --pad is clamp(0.9em,
// 9cqmin, 1.4em).
function cellMetrics(ctx) {
  const w = Number(ctx?.cell?.w) || 0;
  const h = Number(ctx?.cell?.h) || 0;
  const clamp = (lo, value, hi) => Math.min(hi, Math.max(lo, value));
  const cqmin = Math.min(w, h);
  const base = clamp(14, 0.07 * cqmin, 28);
  return { w, h, base, pad: clamp(0.9 * base, 0.09 * cqmin, 1.4 * base) };
}

// The width a row has on one line for its destination and its departures, and
// on a line of their own for the departures alone, in px. The cell's padding,
// the row's, the badge and the gaps between the columns are taken off.
function rowRoom(ctx, alone) {
  const { w, base, pad } = cellMetrics(ctx);
  if (!w) return 0;
  if (alone) return w - (2 * pad + base);
  return w - (2 * pad + base + BADGE_EM * base + 1.5 * base);
}

// The room the stop's label needs at the end of a row, in body ems.
function stopEm(row, showStop) {
  if (!showStop || !row.stop) return 0;
  const metres = row.distance === null || row.distance === undefined ? NaN : Number(row.distance);
  const digits = Number.isFinite(metres) && metres > 0 ? String(Math.round(metres)).length + 5 : 0;
  return 0.3 * (String(row.stop).length + digits) + 0.45;
}

// What a row looks like. ``number`` is how many departures it shows, as many
// as ``count`` asks for wherever they fit. A row on two lines (``stacked``)
// shows them under the badge and the destination; ``beside`` puts the stop at
// the end of that line; ``wrapped`` puts the destination under the badge too.
// An estimate from text lengths; fit() measures the real thing where it can
// and improves on it, or takes off what doesn't fit.
function planRow(ctx, list, count, narrow, showStop, t) {
  const { base } = cellMetrics(ctx);
  const first = list[0];
  const text = CHAR_EM * Math.max(4, String(label(first, t) ?? "").length) * base;
  const stop = stopEm(first, showStop) * base;
  const wanted = list.slice(0, count);
  // A delayed departure is wider: it carries its delay, and the time it was
  // supposed to leave, which is the first thing to go when space is tight.
  const width = (row, planned) => (row.cancel
    ? CANCEL_TIME_EM
    : TIME_EM + (isDelayed(row) ? DELAY_TAG_EM + (planned ? PLANNED_EM : 0) : 0)) * base;
  const gap = TIME_GAP_EM * base;
  const need = (rows, planned, withStop) =>
    rows.reduce((sum, row) => sum + gap + width(row, planned), withStop ? gap + stop : 0);
  const shared = rowRoom(ctx, false);
  const alone = rowRoom(ctx, true);
  const plan = { number: count, stacked: narrow, beside: false, wrapped: false, scale: 1 };

  // All the departures asked for beside the whole destination on one line.
  if (!narrow && text + need(wanted, true, false) <= shared) return plan;

  // Otherwise the departures get a line of their own.
  plan.stacked = true;
  // Optimistic on purpose: a destination that turns out too long simply
  // wraps beside the badge, which takes the same line as this would.
  plan.wrapped = text * WRAP_CHAR_SHARE > alone - (BADGE_EM + 0.75) * base;
  plan.beside = !narrow && showStop && !plan.wrapped;
  for (const planned of [true, false]) {
    if (need(wanted, planned, plan.beside) <= alone) return plan;
    if (need(wanted, planned, false) <= alone) {
      plan.beside = false;
      return plan;
    }
  }
  plan.beside = false;

  // Still too wide: the times shrink a little, down to 70 %, before the
  // board shows fewer of them than asked for.
  const full = need(wanted, false, false);
  if (count > 1 && full > alone) {
    plan.scale = Math.max(TIME_SCALE_MIN, alone / full);
    if (plan.scale * full <= alone) return plan;
  }

  // Last resort: fewer departures than asked for, at their size or shrunk.
  for (let number = count - 1; number > 0; number--) {
    const part = need(wanted.slice(0, number), false, false);
    if (part <= alone) {
      plan.number = number;
      return plan;
    }
    if (part * TIME_SCALE_MIN <= alone) {
      plan.number = number;
      plan.scale = alone / part;
      return plan;
    }
  }
  plan.number = 1;
  return plan;
}

// A row's height in body ems, for the first guess at how many rows a cell
// holds: a row on two lines adds its departures' line, a wrapped destination
// its own, and a stop under the destination one more.
function rowEm(plan, showStop) {
  if (!plan.stacked) return ROW_EM;
  const extra = STACK_EM + (plan.wrapped ? WRAP_EM : 0);
  return ROW_EM + extra + (showStop && !plan.beside && !plan.wrapped ? STOP_LINE_EM : 0);
}

// How many rows a cell holds, estimated from the shell's own metrics:
// --w-font-base is clamp(14px, 7cqmin, 28px), --pad is clamp(0.9em, 9cqmin,
// 1.4em), the title bar is 1.5em high and a --space-4 gap sits under it.
// ``heights`` are the rows' heights in body ems, in order.
function rowsThatFit(ctx, hasTitle, heights) {
  const { w, h, base, pad } = cellMetrics(ctx);
  if (!h) return 0;
  const titleFont = Math.min(28, Math.max(14, 0.07 * Math.min(w, h)));
  const available = h - 2 * pad - (hasTitle ? 1.5 * titleFont + base : 0);
  const gap = ROW_GAP_EM * base;
  let used = 0;
  let number = 0;
  for (const height of heights) {
    const needed = height * base + (number ? gap : 0);
    if (number && used + needed > available) break;
    used += needed;
    number++;
  }
  return Math.max(1, number);
}

// The strip: one group per line, each its badge and its next departures. A
// strip is flat, so its type scales with the height of the cell, and only
// the groups that fit at that size are drawn.
function stripBlock(plan) {
  const marks = plan.marks;
  return `<div class="w-body bv-strip${marks ? " has-marks" : ""}" style="font-size:${plan.base}px">${marks}${plan.lines.map(({ list, times }) => `
    <div class="bv-strip-group">${badge(list[0])}${times.map((row, i) => timeCell(row, i === 0, plan.t)).join("")}</div>`).join("")}</div>`;
}

// The strip: one group per line, each its badge and its next departures. A
// strip is flat, so its type scales with the height of the cell, and only
// the groups that fit at that size are drawn. The marks come first: that the
// board is outdated and the first note always have room, the other notes as
// long as they leave room for a line; those that don't are counted.
function stripPlan(ctx, groups, t, marks = [], vital = 1) {
  const { w, h, pad } = cellMetrics(ctx);
  const base = Math.min(28, Math.max(14, 0.2 * h));
  const room = w - 2 * pad;
  // A mark is drawn a little smaller than the strip's own type.
  const scale = Math.max(12 / base, 0.8);
  const lead = [];
  let leadEm = 0;
  for (const [index, mark] of marks.entries()) {
    // That the board is outdated, and the first note, are always shown. The
    // other notes only while the marks take up to 70 % of the strip, so that
    // a line has room beside them.
    if (index >= vital && leadEm + mark.em > 0.7 * room / base / scale) break;
    lead.push(mark);
    leadEm += mark.em;
  }
  const rest = marks.length - lead.length;
  if (rest) {
    const text = moreText(rest, t);
    lead.push({ html: `<span class="bv-mark">${escapeHtml(text)}</span>`, em: markEm(text) });
    leadEm += markEm(text);
  }
  const inner = Math.max(room * 0.4, room - leadEm * base * scale);
  // A departure with a delay shows a tag and the planned time as well.
  const width = (row) => TIME_EM * (isDelayed(row) ? 1.9 : 1);
  let best = { base, lines: [], t, marks: lead.map((mark) => mark.html).join("") };
  for (const perLine of [2, 1]) {
    const lines = [];
    let used = 0;
    for (const list of groups) {
      const catchable = list.filter((row) => !row.cancel);
      const times = (catchable.length ? catchable : list).slice(0, perLine);
      const size = BADGE_EM + times.reduce((sum, row) => sum + width(row), 0);
      const gap = lines.length ? 1 : 0;
      if (lines.length && (used + gap + size) * base > inner) break;
      lines.push({ list, times });
      used += gap + size;
    }
    if (lines.length >= Math.min(groups.length, 2)) return { ...best, lines };
    if (lines.length > best.lines.length) best = { ...best, lines };
  }
  return best;
}

// Make a row's times smaller, step by step, until ``reason()`` no longer
// holds or they have reached ``floor`` times the row's own font size.
function shrink(reason, row, times, floor) {
  for (let step = 0; step < 8 && reason(); step++) {
    const rowSize = parseFloat(getComputedStyle(row).fontSize);
    const size = parseFloat(getComputedStyle(times).fontSize);
    if (!(size * 0.92 >= floor * rowSize)) break;
    times.style.setProperty("--bv-time-scale", String(Math.max(floor, (size / rowSize) * 0.92)));
  }
}

// Move a row's departures to a line of their own, under the badge and the
// destination, with the stop at their end.
function stackRow(row) {
  const times = row.querySelector(".bv-times");
  if (!times || row.classList.contains("is-stacked")) return;
  row.classList.add("is-stacked");
  const second = document.createElement("div");
  second.className = "bv-second";
  row.insertBefore(second, times);
  second.appendChild(times);
  const stop = row.querySelector(".bv-lead .bv-stop");
  if (stop) second.appendChild(stop);
}

// Take off what the cell doesn't hold: scale the hero down until badge and
// time fit, keep in each row the departures that fit beside its whole
// destination, and cut the list down to the rows the cell really holds.
// Whatever is cut is counted on a last, shorter line. Running it again only
// takes off more, so it is safe to repeat.
function fit(shadow, t, narrow) {
  const clipped = (element) => element.scrollWidth > element.clientWidth + 1;
  // A strip is one line: where it is wider than the cell, its type steps down
  // until it isn't, or down to 12 px.
  const strip = shadow.querySelector(".bv-strip");
  if (strip) {
    for (let step = 0; step < 10 && clipped(strip); step++) {
      const size = parseFloat(getComputedStyle(strip).fontSize);
      if (size <= 12) break;
      strip.style.fontSize = `${Math.max(12, Math.floor(size * 0.9))}px`;
    }
    // Still too wide: the lines at the end go, so that nothing is cut off.
    const groups = [...strip.querySelectorAll(".bv-strip-group")];
    while (clipped(strip) && groups.length) groups.pop().remove();
  }
  const hero = shadow.querySelector(".bv-hero-main");
  if (hero) {
    for (let step = 0; step < 10 && clipped(hero); step++) {
      const scale = (parseFloat(hero.style.getPropertyValue("--bv-hero-scale")) || 1) * 0.9;
      hero.style.setProperty("--bv-hero-scale", String(scale));
    }
  }
  // A row keeps the departures it was given. What gives way, in this order:
  // the time a delayed departure was supposed to leave, the place beside the
  // destination (the departures move to a line of their own), the place of
  // the stop beside the departures, and only then a departure.
  for (const row of shadow.querySelectorAll(".bv-row")) {
    const dir = row.querySelector(".bv-dir");
    const times = row.querySelector(".bv-times");
    if (!dir || !times) continue;
    const stacked = () => narrow || row.classList.contains("is-stacked");
    const second = () => row.querySelector(".bv-second");
    const stop = () => row.querySelector(".bv-second .bv-stop");
    // The departures overflow on their line: on a row's second line that is
    // the line itself that is held back, on a one-line row the departures.
    const tight = () =>
      (second() ? clipped(second()) : clipped(times)) ||
      (!stacked() && clipped(dir)) ||
      (stop() ? clipped(stop()) : false);
    const dropPlanned = () => {
      const planned = times.querySelector(".bv-p");
      if (!planned) return false;
      times.querySelectorAll(".bv-p").forEach((element) => element.remove());
      return true;
    };
    // The struck-through time of a delayed departure, hidden for a trial
    // (it can be shown again) or dropped for good.
    const hidePlanned = (element) => {
      if (!element.querySelector(".bv-p")) return false;
      element.classList.add("is-no-planned");
      return true;
    };
    const showPlanned = (element) => element.classList.remove("is-no-planned");
    const squeeze = (reason) => {
      while (reason() && times.children.length > 1 && dropPlanned());
    };
    squeeze(tight);
    if (!stacked() && clipped(dir)) stackRow(row);
    // The stop doesn't fit beside the departures: it goes under the
    // destination, where it doesn't take their place.
    if (stop() && clipped(stop()) && times.children.length > 1) {
      row.querySelector(".bv-lead").appendChild(stop());
    }
    // A stop drawn under the destination takes a line of its own. It moves
    // up beside the departures where they have room, or make room by doing
    // without the struck-through time of a delayed departure and by the
    // times shrinking a little; if none of that is enough it stays where
    // it was.
    const lead = row.querySelector(".bv-lead");
    const under = lead && lead.querySelector(".bv-stop");
    if (under && stacked() && second() && !row.classList.contains("is-wrapped")) {
      const scale = times.style.getPropertyValue("--bv-time-scale");
      second().appendChild(under);
      if (tight()) {
        const hidden = hidePlanned(times);
        shrink(tight, row, times, 0.85);
        if (tight()) {
          lead.appendChild(under);
          showPlanned(times);
          if (scale) times.style.setProperty("--bv-time-scale", scale);
          else times.style.removeProperty("--bv-time-scale");
        }
      }
    }
    squeeze(tight);
    // Fewer departures than asked for would have to go: the times shrink a
    // little first, down to 70 % of their size.
    const asked = Number(times.dataset.count) || times.children.length;
    if (times.children.length > 1 && times.children.length >= asked) {
      shrink(tight, row, times, TIME_SCALE_MIN);
    }
    squeeze(tight);
    while (tight() && times.children.length > 1) times.lastElementChild.remove();
    // The destination is cut off after two lines beside the badge: it moves
    // under the badge, where it has the whole width.
    if (stacked() && dir.scrollHeight > dir.clientHeight + 1) row.classList.add("is-wrapped");
  }
  const list = shadow.querySelector(".bv-rows");
  if (!list) return;
  const fits = () => list.scrollHeight <= list.clientHeight + 1;
  const rowCount = () => list.querySelectorAll(".list-row").length;
  const drop = () => {
    if (rowCount() > 1) list.removeChild(list.querySelectorAll(".list-row")[rowCount() - 1]);
  };
  while (!fits() && rowCount() > 1) drop();
  const shown = rowCount();
  const hidden = (Number(list.dataset.total) || shown) - shown;
  const old = list.querySelector(".bv-more");
  if (old) old.remove();
  if (hidden > 0) {
    const more = document.createElement("div");
    more.className = "bv-more";
    list.appendChild(more);
    const count = () => {
      more.textContent = moreText(hidden + shown - rowCount(), t);
    };
    count();
    while (!fits() && rowCount() > 1) {
      drop();
      count();
    }
  }
}

// The shell's stylesheet is linked inside the shadow root and the page font
// loads on first use, and both arrive after the markup. So the sizes are
// checked once they are in, and once more after a pause: on a slow server
// either can still be on its way, and text that gets wider later would
// otherwise be left cut off.
async function settle(shadow, t, narrow = false) {
  const link = shadow.querySelector("link");
  if (link && !link.sheet) {
    await new Promise((resolve) => {
      const done = () => {
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(done, 1500);
      link.addEventListener("load", done, { once: true });
      link.addEventListener("error", done, { once: true });
    });
  }
  // Without the shell's stylesheet a measurement describes a layout nobody
  // will see, so the estimate the markup was drawn with stands.
  if (link && !link.sheet) return;
  try {
    if (document.fonts?.ready) await document.fonts.ready;
  } catch { /* no font loading to wait for */ }
  fit(shadow, t, narrow);
  await new Promise((resolve) => {
    setTimeout(resolve, 300);
  });
  fit(shadow, t, narrow);
}

function titleBar(data, t, narrow = false, shortTitle = false) {
  const first = (data.departures ?? [])[0];
  const meta = [];
  let title = data.title || t("departures", "Departures");
  const stations = (Array.isArray(data.stops) ? data.stops : []).map((stop) => stop.name).filter(Boolean);
  // A small cell can't hold two station names beside the time.
  if ((narrow || shortTitle) && !data.title_custom && stations.length > 1) {
    title = `${stations[0]} +${stations.length - 1}`;
  }
  if (data.from_active && data.from) meta.push(`${t("from", "from")} ${escapeHtml(data.from)}`);
  // A narrow title bar has room for the time alone, not the words around it.
  if (data.now) meta.push(narrow ? escapeHtml(data.now) : `${t("as_of", "as of")} ${escapeHtml(data.now)}`);
  if (data.stale) meta.push(`<span class="bv-stale-word">${escapeHtml(t("outdated", "outdated"))}</span>`);
  return `
    <div class="w-title">
      <i class="ph-bold ${first ? iconClass(first) : "ph-bus"}" style="color:var(--accent-4)"></i>
      <h3>${escapeHtml(title)}</h3>
      ${meta.length ? `<span class="w-title-meta">${meta.join(" · ")}</span>` : ""}
    </div>`;
}

// The size class rides on ``.w`` itself: ``.w-body`` has to stay a direct
// flex child of the shell or it stops filling the cell's height.
function shell(body, size, extra = "") {
  return `
    <link rel="stylesheet" href="/static/style/spectra-widgets.css">
    <style>${STYLE}</style>
    <div class="w size-${escapeHtml(size)}${extra ? ` ${escapeHtml(extra)}` : ""}" data-widget="bvg_departures">${body}</div>`;
}

const STYLE = `
  :host { font-family: inherit; }
  .w-title-meta { white-space: nowrap; }
  .bv-stale-word { color: var(--accent-1); font-weight: var(--fw-bold); }

  /* Marks under a board: that it is outdated, and what the server says about
     it. Shown at every size, in the strip and in the fragments too, because
     old departures must never look like current ones. */
  .bv-marks {
    flex: 0 0 auto;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.2em 0.9em;
    padding: 0 var(--space-3);
    min-width: 0;
  }
  .stat-body .bv-marks { justify-content: center; padding: 0; }
  .bv-mark {
    display: inline-flex;
    align-items: center;
    gap: 0.28em;
    font-size: var(--fs-caption);
    font-weight: var(--fw-bold);
    line-height: var(--lh-snug);
    color: var(--text-muted);
    max-width: 100%;
    overflow-wrap: anywhere;
  }
  .bv-mark .ph-bold { font-size: 1.15em; line-height: 1; flex: 0 0 auto; }
  .bv-mark.is-stale { color: var(--accent-1); }

  /* Line signet. The fill is the line's own colour, set inline. */
  .bv-badge {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.14em;
    min-width: 2.1em;
    padding: 0.1em 0.4em;
    border-radius: var(--pill-radius, var(--radius-0));
    font-size: var(--fs-body);
    font-weight: var(--fw-black);
    line-height: 1.25;
    white-space: nowrap;
    flex: 0 0 auto;
  }
  .bv-badge .ph-bold { font-size: 1.05em; line-height: 1; }

  /* Rows: badge, where it goes, then its times. No drawn dividers; the
     zebra fill from the active style and spacing are the whole hierarchy. */
  .bv-row {
    grid-template-columns: auto minmax(0, 1fr) auto;
    gap: var(--space-2) var(--space-3);
    padding: var(--space-1) var(--space-2);
  }
  /* A narrow cell has no room for the destination beside the departures,
     so a row stacks them: badge and destination, then the departures. A
     single row does the same when its destination is too long for the
     space beside even one departure. */
  .is-narrow .bv-row, .bv-row.is-stacked { grid-template-columns: auto minmax(0, 1fr); }
  .is-narrow .bv-times, .bv-row.is-stacked .bv-times { grid-column: 1 / -1; }
  /* On two lines a long destination may wrap once rather than be cut, and
     one too long for the space beside the badge moves under it. */
  .is-narrow .bv-dir, .bv-row.is-stacked .bv-dir {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    white-space: normal;
    line-height: var(--lh-snug);
  }
  .bv-row.is-wrapped .bv-lead { grid-column: 1 / -1; }
  /* The second line of such a row: the departures, and at their end the
     stop they leave from. */
  .bv-second {
    grid-column: 1 / -1;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-3);
    min-width: 0;
  }
  .bv-second .bv-times { flex: 0 0 auto; }
  .bv-second .bv-stop { flex: 0 1 auto; }
  /* Under the destination a long stop name wraps rather than being cut. */
  .bv-lead .bv-stop { white-space: normal; overflow: visible; }
  .bv-lead { min-width: 0; display: flex; flex-direction: column; gap: 0.04em; }
  .bv-dir {
    font-size: var(--fs-body);
    font-weight: var(--fw-semi);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .bv-stop {
    font-size: var(--fs-caption);
    font-weight: var(--fw-bold);
    color: var(--text-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .bv-times {
    display: flex;
    gap: var(--space-2);
    white-space: nowrap;
    flex: 0 0 auto;
    /* Shrunk a little where that keeps every departure asked for on the line. */
    font-size: calc(1em * var(--bv-time-scale, 1));
  }
  .bv-t {
    display: inline-flex;
    align-items: baseline;
    gap: 0.2em;
    padding: 0.06em 0.32em;
    border-radius: var(--radius-0);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  /* The next departure that can be caught. A tint that shows on the plain
     surface and on a zebra row alike. */
  .bv-t.is-next { background: var(--accent-4-soft); }
  .bv-t b {
    font-size: var(--fs-lead);
    font-weight: var(--fw-black);
    line-height: var(--lh-tight);
    letter-spacing: var(--ls-tight);
  }
  .bv-d {
    font-style: normal;
    font-size: var(--fs-label);
    font-weight: var(--fw-bold);
    letter-spacing: var(--ls-label);
  }
  .is-late { color: var(--accent-1); }
  .is-early { color: var(--accent-3); }
  .bv-p { font-size: var(--fs-caption); font-weight: var(--fw-medium); color: var(--text-muted); }
  .bv-times.is-no-planned .bv-p { display: none; }
  .bv-x {
    font-style: normal;
    font-size: var(--fs-caption);
    font-weight: var(--fw-bold);
    color: var(--accent-1);
    white-space: nowrap;
  }
  .is-cancel b {
    text-decoration: line-through;
    text-decoration-thickness: var(--stroke-1);
    color: var(--text-secondary);
  }
  .bv-more {
    font-size: var(--fs-caption);
    font-weight: var(--fw-bold);
    color: var(--text-muted);
    text-align: right;
    padding: 0 var(--space-3);
  }

  /* Hero (xs / sm): the next departure is the whole widget, so it scales
     off cqmin rather than the type scale. */
  .bv-hero {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: var(--space-1);
    text-align: center;
  }
  .bv-hero-main { display: flex; align-items: center; justify-content: center; gap: var(--space-2); min-width: 0; max-width: 100%; }
  .size-xs .bv-hero .bv-badge { font-size: calc(clamp(0.9em, 13cqmin, 1.8em) * var(--bv-hero-scale, 1)); }
  .bv-hero-time {
    display: inline-flex;
    align-items: baseline;
    gap: 0.2em;
    font-size: calc(clamp(1.9em, 27cqmin, 5em) * var(--bv-hero-scale, 1));
    font-weight: var(--fw-black);
    line-height: var(--lh-tight);
    letter-spacing: var(--ls-tight);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  /* A delay beside the time needs the room: the pair is one step smaller. */
  .has-delay .bv-hero-time { font-size: calc(clamp(1.7em, 23cqmin, 4.4em) * var(--bv-hero-scale, 1)); }
  .bv-hero-time s { text-decoration-thickness: var(--stroke-1); color: var(--text-secondary); }
  .bv-hero-dir {
    max-width: 100%;
    font-size: clamp(0.8em, 6cqmin, 1.25em);
    font-weight: var(--fw-semi);
    color: var(--text-secondary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .bv-then {
    display: flex;
    justify-content: center;
    gap: var(--space-2);
    max-width: 100%;
    font-size: var(--fs-label);
    font-weight: var(--fw-bold);
    color: var(--text-muted);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
  }
  .bv-then .bv-line { color: var(--text-secondary); }
  .bv-hero-icon { font-size: clamp(1.8em, 22cqmin, 5em); line-height: 1; }
  .bv-empty { font-size: var(--fs-body); font-weight: var(--fw-semi); }

  /* A message in a flat cell: one line, no icon above it. */
  .bv-flat { justify-content: center; align-items: center; text-align: center; }

  /* Strip: the lines side by side on one line. It is flat, so its type
     scales with the height of the cell rather than its smaller side. */
  .bv-strip {
    flex-direction: row;
    align-items: center;
    justify-content: space-around;
    gap: var(--space-4);
    overflow: hidden;
    font-size: clamp(14px, 20cqh, 28px);
  }
  .bv-strip-group { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
  /* With a mark in it the strip starts at the left, so that what doesn't fit
     is cut at its end and not at both ends. */
  .bv-strip.has-marks { justify-content: flex-start; }
  .bv-strip .bv-marks { flex-direction: row; flex-wrap: nowrap; padding: 0; flex: 0 0 auto; }
  .bv-strip .bv-mark { font-size: max(12px, 0.8em); white-space: nowrap; }
  .size-xs .bv-mark, .stat-body .bv-mark { font-size: var(--fs-caption); }
`;

export default async function render(shadow, ctx) {
  const t = (key, fallback) => (ctx?.t ? ctx.t(key, fallback) : fallback);
  const data = ctx?.data ?? {};
  const size = ctx?.cell?.size || "md";
  const cellOptions = ctx?.cell?.options ?? {};
  const departures = Array.isArray(data.departures) ? data.departures : [];
  const chronological = cellOptions.layout === "time";
  const count = Math.min(6, Math.max(1, Math.round(Number(cellOptions.count) || 3)));
  // Two stations on one board make "which stop" worth saying.
  const showStop = new Set(departures.map((row) => row.station).filter(Boolean)).size > 1;
  const { w, h, base } = cellMetrics(ctx);
  // A cell this flat is a strip: the lines are laid out side by side.
  const flat = h > 0 && h <= STRIP_MAX_H && w >= STRIP_MIN_W;
  const heading = size === "xs" ? "" : `<div class="w-title"><i class="ph-bold ph-warning-circle"></i><h3>${escapeHtml(t("departures", "Departures"))}</h3></div>`;

  if (data.error) {
    const key = MESSAGE_KEY[data.error];
    const text = key ? t(key, data.error) : data.error;
    // A flat cell has one line for the message, not a title and an icon.
    shadow.innerHTML = shell(
      flat
        ? `<div class="w-body bv-flat"><p class="u-muted bv-empty">${escapeHtml(text)}</p></div>`
        : `${heading}${emptyBlock(text, "ph-warning-circle", "var(--accent-2)")}`,
      size,
    );
    await settle(shadow, t);
    return;
  }

  const fragment = ctx?.fragment || "full";
  const first = departures.find((row) => !row.cancel) ?? departures[0];

  if (!departures.length) {
    // A note says why the board is empty where the server named a reason.
    const notes = noteKeys(data);
    const text = notes.length
      ? notes.map((key) => t(key, NOTE_TEXT[key] || key)).join(" ")
      : t("no_departures", "No departures in the time window");
    shadow.innerHTML = shell(
      flat
        ? `<div class="w-body bv-flat"><p class="u-muted bv-empty">${escapeHtml(text)}</p></div>${staleBlock(data, t)}`
        : `${size === "xs" ? "" : titleBar(data, t)}${emptyBlock(text, "ph-clock", "var(--text-muted)", staleBlock(data, t))}`,
      size,
    );
    await settle(shadow, t);
    return;
  }

  // Departures grouped by line and direction, in the order they leave.
  const groups = [];
  const byLine = new Map();
  for (const row of departures) {
    const groupKey = `${row.line}|${label(row, t)}|${showStop ? row.station : ""}`;
    if (!byLine.has(groupKey)) {
      byLine.set(groupKey, []);
      groups.push(byLine.get(groupKey));
    }
    byLine.get(groupKey).push(row);
  }

  // Fragments: the canvas editor can place one part of the widget on its
  // own. Each paints self-contained, filling its box, with no title bar.
  if (fragment === "next") {
    shadow.innerHTML = shell(`<div class="w-body stat-body">${heroBlock(first, departures, "sm", t, 3, marksBlock(data, t))}</div>`, "sm");
    await settle(shadow, t);
    return;
  }

  // A strip: the lines side by side, each with its next departures. It is a
  // fragment, and what a flat cell gets instead of a hero it wouldn't fit.
  const asStrip = fragment === "strip" || (fragment === "full" && flat);
  if (asStrip) {
    // In a strip a line is one group, whatever way it is going.
    const lines = new Map();
    for (const row of departures) {
      if (!lines.has(row.line)) lines.set(row.line, []);
      lines.get(row.line).push(row);
    }
    const marks = markList(data, t);
    shadow.innerHTML = shell(stripBlock(stripPlan(ctx, [...lines.values()], t, marks, data.stale ? 2 : 1)), "md");
    await settle(shadow, t);
    return;
  }

  // The hero: the next departure alone, big. It is all an xs cell holds, and
  // what a cell asks for with the "next" layout.
  if (size === "xs" || cellOptions.layout === "next") {
    shadow.innerHTML = shell(
      `${size === "xs" ? "" : titleBar(data, t)}<div class="w-body stat-body">${heroBlock(first, departures, size, t, count, marksBlock(data, t))}</div>`,
      size,
    );
    await settle(shadow, t);
    return;
  }

  // The list. Each row shows as many of its departures as "How many" asks
  // for, side by side, and takes a second line where the cell hasn't the
  // width for them beside the destination. How many rows fit is worked out
  // from the cell's size first, so the board is right even where the shell's
  // stylesheet can't be measured in time; settle() refines it where it can.
  const narrow = w > 0 && rowRoom(ctx, false) - TIME_EM * base < 13 * CHAR_EM * base;
  const planFor = (list) => planRow(ctx, list, chronological ? 1 : count, narrow, showStop, t);
  const rows = chronological ? departures.map((row) => [row]) : groups;
  const marks = marksBlock(data, t, false);
  const fitting = rowsThatFit(ctx, true, rows.map((list) => rowEm(planFor(list), showStop)));
  const shown = Math.max(1, Math.min(rows.length, fitting));
  const hidden = rows.length - shown;
  shadow.innerHTML = shell(
    `${titleBar(data, t, narrow, w > 0 && w < 700)}${marks}<div class="w-body list-body bv-rows" data-total="${rows.length}">${
      chronological
        ? timeRows(departures.slice(0, shown), planFor, showStop, t)
        : lineRows(groups.slice(0, shown), planFor, showStop, t)
    }${hidden > 0 ? `<div class="bv-more">${escapeHtml(moreText(hidden, t))}</div>` : ""}</div>`,
    size,
    narrow ? "is-narrow" : "",
  );
  await settle(shadow, t, narrow);
}
