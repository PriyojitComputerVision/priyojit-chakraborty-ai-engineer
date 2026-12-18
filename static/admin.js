// Admin dashboard: refresh the visitor chat history without reloading the page.
// Everything is built with textContent/createElement (no innerHTML), so visitor
// text can never be interpreted as HTML.
// Back link: return to the previous page when it was on this site; otherwise
// (opened directly or from another site) follow its href to the main page.
(() => {
  "use strict";

  const back = document.querySelector("[data-back]");
  if (!back) return;
  back.addEventListener("click", (event) => {
    // Coming from another admin page (e.g. after an upload) would just reload the
    // dashboard, so only step back to a non-admin page of this site.
    let sameSite = false;
    try {
      const previous = new URL(document.referrer);
      sameSite = previous.origin === window.location.origin
        && !previous.pathname.startsWith("/admin");
    } catch {
      sameSite = false;
    }
    if (sameSite && window.history.length > 1) {
      event.preventDefault();
      window.history.back();
    }
  });
})();

(() => {
  "use strict";

  const log = document.getElementById("chat-log");
  if (!log) return;
  const live = document.getElementById("chat-live");
  const source = log.dataset.src;
  const INTERVAL_MS = 5000;
  let signature = "";
  let timer = null;

  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const message = (className, text) => {
    log.replaceChildren(el("p", className, text));
  };

  // The same safe Markdown subset as app/admin_markdown.py, built with DOM nodes:
  // headings, - / 1. lists, **bold**, *italic*, `code`, and http(s) or /path links.
  const INLINE = /(`[^`\n]{1,300}`|\[[^\]\n]{1,200}\]\((?:https?:\/\/|\/(?!\/))[^\s()<>"']{1,500}\)|\*\*[^*\s][^*\n]*\*\*|\*[^*\s][^*\n]*\*)/g;
  const inline = (parent, text) => {
    let position = 0;
    for (const match of text.matchAll(INLINE)) {
      if (match.index > position) parent.append(text.slice(position, match.index));
      const token = match[0];
      if (token.startsWith("`")) {
        parent.append(el("code", "", token.slice(1, -1)));
      } else if (token.startsWith("[")) {
        const split = token.indexOf("](");
        const link = el("a");
        link.href = token.slice(split + 2, -1);
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        inline(link, token.slice(1, split));
        parent.append(link);
      } else if (token.startsWith("**")) {
        const strong = el("strong");
        inline(strong, token.slice(2, -2));
        parent.append(strong);
      } else {
        const em = el("em");
        inline(em, token.slice(1, -1));
        parent.append(em);
      }
      position = match.index + token.length;
    }
    if (position < text.length) parent.append(text.slice(position));
  };
  const markdown = (text) => {
    const box = el("div", "a md");
    let paragraph = null;
    let list = null;
    for (const line of String(text).replace(/\r\n/g, "\n").split("\n")) {
      const stripped = line.trim();
      if (!stripped) { paragraph = null; list = null; continue; }
      const heading = stripped.match(/^#{1,6}\s+(.*)$/);
      if (heading) {
        paragraph = null; list = null;
        const p = el("p", "md-h");
        const strong = el("strong");
        inline(strong, heading[1]);
        p.append(strong);
        box.append(p);
        continue;
      }
      const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
      const numbered = bullet ? null : line.match(/^\s*\d{1,3}[.)]\s+(.*)$/);
      if (bullet || numbered) {
        paragraph = null;
        const tag = bullet ? "UL" : "OL";
        if (!list || list.tagName !== tag) { list = el(tag.toLowerCase()); box.append(list); }
        const item = el("li");
        inline(item, (bullet || numbered)[1]);
        list.append(item);
        continue;
      }
      list = null;
      if (paragraph) paragraph.append(el("br"));
      else { paragraph = el("p"); box.append(paragraph); }
      inline(paragraph, stripped);
    }
    return box;
  };

  const turnNode = (turn) => {
    const wrap = el("div", "chat-turn");
    wrap.append(el("p", "q", turn.question), markdown(turn.answer));
    const meta = el("div", "chat-meta");
    const kind = String(turn.outcome).split(":")[0].replace(/[^a-z_]/g, "");
    meta.append(el("span", "", turn.label), el("span", `badge ${kind}`, String(turn.outcome).replace(/_/g, " ")));
    if (Array.isArray(turn.pages) && turn.pages.length) {
      meta.append(el("span", "", `pages ${turn.pages.join(", ")}`));
    }
    wrap.append(meta);
    return wrap;
  };

  const render = (payload) => {
    if (payload.status === "off") return message("hint", "Chat history is turned off (CHAT_LOG_MAX_CONVERSATIONS=0).");
    if (payload.status === "error") return message("error", "Chats are unavailable (database error).");
    if (!payload.conversations.length) return message("", "No chats yet.");

    const open = new Set(
      [...log.querySelectorAll("details[open]")].map((node) => node.dataset.session),
    );
    const fragment = document.createDocumentFragment();
    for (const conversation of payload.conversations) {
      const details = el("details");
      details.dataset.session = conversation.session;
      if (open.has(conversation.session)) details.open = true;
      const count = conversation.turns.length;
      const summary = el("summary");
      summary.append(
        el("strong", "", conversation.last_label),
        el("span", "first-q", conversation.turns[0]?.question ?? ""),
        el("span", "badge", `${count} question${count === 1 ? "" : "s"}`),
        el("span", "hint", `session ${conversation.session}`),
      );
      details.append(summary, ...conversation.turns.map(turnNode));
      fragment.append(details);
    }
    log.replaceChildren(fragment);
  };

  const refresh = async () => {
    try {
      const response = await fetch(source, {
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (response.status === 401 || response.status === 403) {
        // Signed out or admin session expired: stop polling, show the login page.
        stop();
        window.location.reload();
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      const payload = await response.json();
      const next = JSON.stringify(payload);
      if (next !== signature) {
        signature = next;
        render(payload);
      }
      if (live) {
        live.hidden = false;
        live.classList.remove("stale");
        live.title = `Updated ${new Date().toLocaleTimeString()}`;
      }
    } catch {
      if (live) {
        live.classList.add("stale");
        live.title = "Connection problem; retrying";
      }
    }
  };

  const start = () => {
    if (timer === null) {
      refresh();
      timer = window.setInterval(refresh, INTERVAL_MS);
    }
  };
  const stop = () => {
    if (timer !== null) {
      window.clearInterval(timer);
      timer = null;
    }
  };

  // Poll only while the tab is visible; catch up immediately when it returns.
  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : start()));
  if (!document.hidden) start();
})();

// Today at a glance: calls made today (green / yellow / red light) and the
// visitor count from Tilly, refreshed while the tab is visible.
(() => {
  "use strict";

  const body = document.getElementById("stats-body");
  if (!body) return;
  const live = document.getElementById("stats-live");
  const INTERVAL_MS = 15000;
  const LIGHTS = ["green", "yellow", "red"];
  let timer = null;
  const number = (value) => Number(value).toLocaleString("en-IN");
  const set = (name, text) => {
    const node = body.querySelector(`[data-stat="${name}"]`);
    if (node) node.textContent = text;
  };

  const render = (payload) => {
    const { calls, visitors } = payload;
    // calls is null unless the admin holds admin:view_llm_usage (RBAC + ABAC).
    const light = body.querySelector('[data-stat="light"]');
    if (calls && light) {
      const colour = calls.level === "stopped" ? "red" : calls.level;
      LIGHTS.forEach((name) => light.classList.toggle(name, name === colour));
      light.setAttribute("aria-label", calls.level_text);
    }
    if (calls) {
      set("calls", `${number(calls.used)} / ${number(calls.limit)}`);
      set("calls-note", `${calls.level_text} · ${number(calls.remaining)} left · resets ${calls.resets_at_label}`);
    }
    if (visitors.status === "ok") {
      set("visitors-total", number(visitors.total));
      set("visitors-today", `${number(visitors.today)} today · counting since ${visitors.since}`);
    }
    const rowsInto = (name, rows) => {
      const list = body.querySelector(`[data-stat="${name}"]`);
      if (!list) return;
      list.replaceChildren(...rows.map(([label, value]) => {
        const row = document.createElement("li");
        const left = document.createElement("span");
        left.textContent = label;
        const right = document.createElement("b");
        right.textContent = value;
        row.append(left, right);
        return row;
      }));
    };
    // Resume PDF downloads, by the link or site they came from.
    const downloads = payload.downloads;
    if (downloads && downloads.status === "ok") {
      set("downloads-total", number(downloads.total));
      set("downloads-today", `${number(downloads.today)} today`);
      set("downloads-split", `Website ${number(downloads.website)} · Chatbot ${number(downloads.chatbot)}`);
      rowsInto("downloads-sources", downloads.sources.map((item) => [item.source, number(item.count)]));
    }
    // Clicks on the LinkedIn, GitHub, email and phone links.
    const clicks = payload.clicks;
    if (clicks && clicks.status === "ok") {
      set("clicks-total", number(clicks.total));
      set("clicks-today", `${number(clicks.today)} today · once per browser, link and day`);
      set("clicks-split", `Website ${number(clicks.website)} · Chatbot ${number(clicks.chatbot)}`);
      rowsInto("clicks-links", clicks.links.map((item) => [item.label, `Website ${number(item.website)} · Chatbot ${number(item.chatbot)}`]));
    }
    // Top 10 visitor locations (city, state, country), today's and all-time counts.
    const locations = payload.locations;
    if (locations && locations.status === "ok") {
      set("locations-today-head", `Today (${locations.date})`);
      const table = body.querySelector('[data-stat="locations-rows"]');
      if (table) {
        const cells = (values, span) => {
          const row = document.createElement("tr");
          values.forEach((text) => {
            const cell = document.createElement("td");
            if (span) cell.colSpan = span;
            cell.textContent = text;
            row.append(cell);
          });
          return row;
        };
        const rows = locations.top.map((place, index) =>
          cells([String(index + 1), place.label, number(place.today), number(place.total)]));
        table.replaceChildren(...(rows.length ? rows : [cells(["No locations recorded yet."], 4)]));
      }
      set("locations-unknown",
        `Opted out (Global Privacy Control or Do Not Track): ${number(locations.opted_out_today)} today · `
        + `${number(locations.opted_out_total)} all time. Unknown place: ${number(locations.unknown_today)} today · `
        + `${number(locations.unknown_total)} all time (visits before locations were recorded, or not found).`);
    }
  };

  const refresh = async () => {
    try {
      const response = await fetch(body.dataset.src, {
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (response.status === 401 || response.status === 403) {
        stop();
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      render(await response.json());
      if (live) {
        live.hidden = false;
        live.classList.remove("stale");
        live.title = `Updated ${new Date().toLocaleTimeString()}`;
      }
    } catch {
      if (live) {
        live.classList.add("stale");
        live.title = "Connection problem; retrying";
      }
    }
  };

  const start = () => {
    if (timer === null) {
      timer = window.setInterval(refresh, INTERVAL_MS);
      if (live) live.hidden = false;
    }
  };
  const stop = () => {
    if (timer !== null) {
      window.clearInterval(timer);
      timer = null;
    }
  };

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else { refresh(); start(); }
  });
  if (!document.hidden) start();
})();

// Every other section (answer feedback, contact messages, resume status,
// certificates) refreshes on its own too, from GET /admin/live (its own admin
// RBAC + ABAC grant): each [data-refresh] section that changed is swapped in. A section is left
// alone while the admin is typing or has a form field focused in it, and the
// scroll position of its lists is kept.
(() => {
  "use strict";

  const sections = () => [...document.querySelectorAll("[data-refresh][id]")];
  if (!sections().length) return;
  const INTERVAL_MS = 20000;
  let timer = null;
  const dirty = new Set();

  document.addEventListener("input", (event) => {
    const section = event.target.closest && event.target.closest("[data-refresh][id]");
    if (section) dirty.add(section.id);
  });

  const busy = (section) => {
    if (dirty.has(section.id)) return true;
    const active = document.activeElement;
    return Boolean(active && section.contains(active) && !active.matches(".live-button") && /^(INPUT|SELECT|TEXTAREA|BUTTON)$/.test(active.tagName));
  };

  const markLive = (section, stale) => {
    const heading = section.querySelector("h2");
    if (!heading) return;
    let live = heading.querySelector(".live[data-auto]");
    if (!live) {
      // The auto-refresh icon: spins on each refresh; press it to refresh now.
      live = document.createElement("button");
      live.type = "button";
      live.className = "live live-button";
      live.dataset.auto = "";
      const icon = document.createElement("span");
      icon.className = "refresh-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = "⟳";
      live.append(icon, " auto-refresh");
      live.addEventListener("click", () => refresh());
      heading.append(live); // spaced by CSS (.live margin), so the heading text is unchanged
    }
    live.classList.toggle("stale", stale);
    const when = stale ? "Connection problem; retrying" : `Updated ${new Date().toLocaleTimeString()}`;
    live.title = `${when}. Refreshes every ${INTERVAL_MS / 1000} seconds; press to refresh now.`;
    live.setAttribute("aria-label", `Auto-refresh on. ${when}. Refresh now`);
  };

  const spin = (on) => document.querySelectorAll(".live").forEach((node) => node.classList.toggle("spinning", on));

  const refresh = async () => {
    spin(true);
    window.setTimeout(() => spin(false), 900);
    try {
      const response = await fetch("/admin/live", {
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (response.status === 401 || response.status === 403) {
        // Signed out, the admin session expired, or the live grant is missing.
        stop();
        window.location.reload();
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      const payload = await response.json();
      // Server-rendered and escaped by app.admin; parsed inertly (no scripts run).
      const doc = new DOMParser().parseFromString(Object.values(payload.sections || {}).join(""), "text/html");
      const freshById = (id) => doc.getElementById(id);
      for (const section of sections()) {
        const fresh = freshById(section.id);
        if (!fresh || busy(section)) { markLive(section, false); continue; }
        // Compare without the auto-refresh icon this script added.
        const strip = (node) => { const copy = node.cloneNode(true); copy.querySelectorAll(".live[data-auto]").forEach((live) => live.remove()); return copy; };
        if (!strip(fresh).isEqualNode(strip(section))) {
          const scrolls = [...section.querySelectorAll(".scroll-box")].map((box) => box.scrollTop);
          section.replaceChildren(...[...fresh.childNodes].map((node) => document.importNode(node, true)));
          section.querySelectorAll(".scroll-box").forEach((box, index) => { box.scrollTop = scrolls[index] || 0; });
        }
        markLive(section, false);
      }
    } catch {
      sections().forEach((section) => markLive(section, true));
    }
  };

  const start = () => {
    if (timer === null) timer = window.setInterval(refresh, INTERVAL_MS);
  };
  const stop = () => {
    if (timer !== null) {
      window.clearInterval(timer);
      timer = null;
    }
  };

  document.addEventListener("submit", (event) => {
    const section = event.target.closest && event.target.closest("[data-refresh][id]");
    if (section) dirty.delete(section.id);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else { refresh(); start(); }
  });
  if (!document.hidden) { sections().forEach((section) => markLive(section, false)); start(); }
})();

// Maintenance buttons (Refresh database now, Reload IP location data): ask
// first. Delegated, so it still works after the live refresh swaps the section in.
document.addEventListener("submit", (event) => {
  const form = event.target;
  const question = form instanceof HTMLFormElement ? form.dataset.confirm : undefined;
  if (question && !window.confirm(question)) event.preventDefault();
});

// Resume upload: the browser refuses a file over the size the server accepts
// (data-max-bytes), before sending it. The server checks type and size again.
document.addEventListener("change", (event) => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || input.type !== "file" || !input.dataset.maxBytes) return;
  const limit = Number(input.dataset.maxBytes);
  const file = input.files && input.files[0];
  const tooBig = Boolean(file && limit > 0 && file.size > limit);
  input.setCustomValidity(tooBig ? `This file is over ${(limit / 1048576).toFixed(1)} MB. Choose a smaller PDF.` : "");
  if (tooBig) input.reportValidity();
});
