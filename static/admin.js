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

  const turnNode = (turn) => {
    const wrap = el("div", "chat-turn");
    wrap.append(el("p", "q", turn.question), el("p", "a", turn.answer));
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
