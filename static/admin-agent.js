// The Admin agent (the manager), and Bruno, the bouncer, on the admin pages, and
// Bruno alone on the "Page not found" (404) and "Not allowed" (403) pages, where
// he stands at the door and says which it is (app/stop_page.py renders his words,
// so they read without JS).
// Dashboard: the Admin agent welcomes the admin after signing in, then acts out every
// admin action with its own props: he pulls up his desk and opens his notes
// for the stats and the latest 60 chats, opens the post for messages, files the
// new resume in the cabinet, stamps certificates APPROVED or REJECTED, pins a
// new one up, scans the PDF with a magnifier, and waves on sign out.
// Everything is built with createElement/textContent, never as HTML strings.
(() => {
  "use strict";

  const office = document.getElementById("office");
  if (!office) return;

  const SVG = "http://www.w3.org/2000/svg";
  const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const svg = (tag, attrs = {}, className = "") => {
    const node = document.createElementNS(SVG, tag);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
    if (className) node.setAttribute("class", className);
    return node;
  };

  // ---- the people -------------------------------------------------------------------
  function person(kind) {
    const root = svg("svg", { viewBox: "0 0 48 52", width: "56", height: "60", "aria-hidden": "true", focusable: "false" }, `agent agent-${kind}`);
    const body = svg("g", {}, "agent-body");
    body.append(
      svg("path", { d: "M7 52 C7 41 15 37 24 37 C33 37 41 41 41 52 Z" }, "agent-shirt"),
      svg("rect", { x: "20.5", y: "30", width: "7", height: "8", rx: "2" }, "agent-skin"),
      svg("circle", { cx: "12.6", cy: "22", r: "2.6" }, "agent-skin"),
      svg("circle", { cx: "35.4", cy: "22", r: "2.6" }, "agent-skin"),
      svg("ellipse", { cx: "24", cy: "21", rx: "11", ry: "12" }, "agent-skin"),
    );
    if (kind === "manager") {
      body.append(
        svg("path", { d: "M13 19 C12 10 18 6 24 7 C27 5 34 8 35.5 13 C36 16 35.5 18 35 20 C33 16 30 14.5 27 15 C24 12.5 17 14 13 19 Z" }, "agent-hair"),
        svg("path", { d: "M18.4 37.6 L24 49 L29.6 37.6 L27.6 37 L24 41.6 L20.4 37 Z" }, "manager-shirt"),
        svg("path", { d: "M23 41.2 L25 41.2 L25.8 48.4 L24 50.4 L22.2 48.4 Z" }, "manager-tie"),
        svg("path", { d: "M17.6 37.8 L21.6 46.6 L19 47.4 L15.4 39.4 Z M30.4 37.8 L26.4 46.6 L29 47.4 L32.6 39.4 Z" }, "manager-lapel"),
        svg("path", { d: "M31.6 43.4 L34.8 43.4 L34.4 45 L32 45 Z" }, "manager-pocket"),
        svg("circle", { cx: "20", cy: "21.5", r: "1.5" }, "agent-eye"),
        svg("circle", { cx: "28", cy: "21.5", r: "1.5" }, "agent-eye"),
        svg("path", { d: "M20.5 27 Q24 30 27.5 27" }, "agent-mouth"),
        // A waving arm, raised for the welcome and the goodbye.
        svg("path", { d: "M38 44 C42 40 44 34 43 29" }, "agent-arm wave-arm"),
        svg("circle", { cx: "43", cy: "28", r: "2.6" }, "agent-skin wave-arm"),
      );
    } else {
      body.append(
        svg("path", { d: "M16.5 19.4 L22.6 19.4 L22 23.4 L17 23.4 Z M25.4 19.4 L31.5 19.4 L31 23.4 L26 23.4 Z M22.6 20 L25.4 20" }, "bouncer-shades"),
        svg("path", { d: "M35.6 23.5 C37.6 25.5 37.6 29 35 31.5" }, "bouncer-wire"),
        svg("path", { d: "M11 46 C16 42.5 32 42.5 37 46 L37 50 C32 47 16 47 11 50 Z" }, "bouncer-arms"),
        svg("path", { d: "M20.5 27.6 L27.5 27.6" }, "agent-mouth"),
      );
    }
    root.append(body);
    return root;
  }

  // ---- the props: one per kind of admin action ------------------------------------
  function props() {
    const root = svg("svg", { viewBox: "0 0 90 60", width: "105", height: "70", "aria-hidden": "true", focusable: "false" }, "props");
    const group = (name, ...parts) => {
      const node = svg("g", {}, `prop prop-${name}`);
      node.append(...parts);
      return node;
    };
    const text = (x, y, value, className) => {
      const node = svg("text", { x, y, "text-anchor": "middle" }, className);
      node.textContent = value;
      return node;
    };
    root.append(
      // The desk he pulls up, with the notes he opens on it.
      group("desk",
        svg("rect", { x: "4", y: "38", width: "82", height: "6", rx: "1.5" }, "desk-top"),
        svg("path", { d: "M10 44 L10 59 M80 44 L80 59" }, "desk-leg"),
        svg("rect", { x: "58", y: "44", width: "18", height: "10", rx: "1" }, "desk-drawer"),
      ),
      group("notes",
        svg("path", { d: "M45 37 L26 37 L28 22 L45 24 Z" }, "notes-page notes-left"),
        svg("path", { d: "M45 37 L64 37 L62 22 L45 24 Z" }, "notes-page notes-right"),
        svg("path", { d: "M31 27 L42 28 M31 30.5 L42 31.5 M48 28 L59 27 M48 31.5 L59 30.5" }, "notes-lines"),
      ),
      group("mail",
        svg("rect", { x: "30", y: "18", width: "30", height: "19", rx: "1.5" }, "mail-envelope"),
        svg("path", { d: "M30 18.5 L45 29 L60 18.5" }, "mail-flap"),
        svg("rect", { x: "34", y: "9", width: "22", height: "13", rx: "1" }, "mail-letter"),
      ),
      group("filing",
        svg("rect", { x: "62", y: "6", width: "22", height: "32", rx: "1.5" }, "cabinet"),
        svg("path", { d: "M62 16.6 L84 16.6 M62 27.3 L84 27.3 M70 11 L76 11 M70 21.6 L76 21.6 M70 32.3 L76 32.3" }, "cabinet-lines"),
        svg("path", { d: "M30 22 L52 22 L54 35 L28 35 Z" }, "folder"),
        text("41", "31.4", "PDF", "folder-label"),
      ),
      group("approve",
        svg("rect", { x: "26", y: "20", width: "38", height: "17", rx: "1" }, "cert-sheet"),
        svg("path", { d: "M45 4 L45 13 M39 13 L51 13 L51 17 L39 17 Z" }, "stamp stamp-approve"),
        text("45", "31.6", "APPROVED", "stamp-mark stamp-mark-approve"),
      ),
      group("reject",
        svg("rect", { x: "26", y: "20", width: "38", height: "17", rx: "1" }, "cert-sheet"),
        svg("path", { d: "M45 4 L45 13 M39 13 L51 13 L51 17 L39 17 Z" }, "stamp stamp-reject"),
        text("45", "31.6", "REJECTED", "stamp-mark stamp-mark-reject"),
      ),
      group("pin",
        svg("rect", { x: "20", y: "4", width: "50", height: "33", rx: "1.5" }, "pin-board"),
        svg("rect", { x: "33", y: "12", width: "24", height: "16", rx: "1" }, "pin-card"),
        svg("circle", { cx: "45", cy: "12", r: "2" }, "pin-head"),
      ),
      group("scan",
        svg("rect", { x: "28", y: "8", width: "26", height: "29", rx: "1" }, "scan-page"),
        svg("path", { d: "M32 15 L50 15 M32 20 L50 20 M32 25 L46 25 M32 30 L48 30" }, "notes-lines"),
        svg("circle", { cx: "52", cy: "20", r: "7" }, "scan-lens"),
        svg("path", { d: "M57 25 L63 31" }, "scan-handle"),
      ),
    );
    return root;
  }

  office.querySelectorAll("[data-figure]").forEach((slot) => slot.append(person(slot.dataset.figure)));
  const propsSlot = office.querySelector(".office-props");
  if (propsSlot) propsSlot.append(props());

  // The door pages (404 / 403): Bruno stands there and counts down to the home
  // page (the page's meta refresh does the actual redirect, even without JS).
  const redirect = document.querySelector("[data-redirect-seconds]");
  const countdown = redirect && redirect.querySelector("[data-countdown]");
  if (countdown) {
    let left = Number(redirect.dataset.redirectSeconds) || 0;
    const timer = setInterval(() => {
      left = Math.max(0, left - 1);
      countdown.textContent = String(left);
      if (left === 0) clearInterval(timer);
    }, 1000);
  }

  if (office.dataset.scene !== "desk") {
    if (office.querySelector(".office-line-bouncer")) office.classList.add("has-bouncer");
    return;
  }

  // ---- the dashboard: the Admin agent acts out each action -----------------------------------
  const ACTS = ["welcome", "desk", "notes", "mail", "filing", "approve", "reject", "pin", "scan", "goodbye"];
  const line = office.querySelector(".office-line-manager .office-text");
  let clearTimer = 0;

  function act(name, text, props = []) {
    ACTS.forEach((item) => office.classList.remove(`act-${item}`));
    void office.offsetWidth; // restart the animations
    office.classList.add(`act-${name}`, ...props.map((item) => `act-${item}`));
    office.classList.remove("is-minimised");
    if (line && text) line.textContent = text;
    clearTimeout(clearTimer);
    clearTimer = setTimeout(() => ACTS.forEach((item) => office.classList.remove(`act-${item}`)), 6000);
  }

  const read = (selector) => document.querySelector(selector)?.textContent.trim() || "";
  const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

  const notesOn = {
    stats() {
      const calls = read('[data-stat="calls"]');
      const note = read('[data-stat="calls-note"]');
      const total = read('[data-stat="visitors-total"]');
      const today = read('[data-stat="visitors-today"]');
      const parts = [];
      if (calls) parts.push(`LLM calls today: ${calls} (${note.split(" · ")[0].toLowerCase()})`);
      if (total) parts.push(`visitors: ${total} in total, ${today.split(" · ")[0]}`);
      const pdfs = read('[data-stat="downloads-total"]');
      if (pdfs) parts.push(`resume PDF downloads: ${pdfs}, ${read('[data-stat="downloads-today"]')}`);
      const links = read('[data-stat="clicks-total"]');
      if (links) parts.push(`profile link clicks: ${links}, ${read('[data-stat="clicks-today"]').split(" · ")[0]}`);
      return parts.length
        ? `Desk pulled up, notes open. ${parts.join("; ")}.`
        : "Desk pulled up, notes open: today's figures aren't in yet.";
    },
    messages() {
      const rows = document.querySelectorAll("#messages tbody tr");
      if (!rows.length) return "I've opened the post: no contact messages yet.";
      const newest = rows[0].querySelector("td")?.textContent.trim() || "";
      return `I've opened the post: ${plural(rows.length, "contact message")}, the newest received ${newest}.`;
    },
    chats() {
      const conversations = document.querySelectorAll("#chat-log details");
      if (!conversations.length) return "Desk pulled up, notes open: no visitor chats yet.";
      const questions = [...conversations].reduce((sum, item) => sum + item.querySelectorAll(".chat-turn").length, 0);
      const newest = conversations[0].querySelector("summary strong")?.textContent.trim() || "";
      return `Desk pulled up, notes open on the latest 60 conversations: ${plural(conversations.length, "conversation")}, ${plural(questions, "question")}, the newest at ${newest}.`;
    },
    feedback() {
      const items = document.querySelectorAll("#feedback .fb-item");
      if (!items.length) return "Felix and Fern's clipboard is empty: no answer ratings yet.";
      const up = document.querySelectorAll("#feedback .fb-item.up").length;
      const down = document.querySelectorAll("#feedback .fb-item.down").length;
      const blocked = document.querySelectorAll("#feedback .fb-item .badge.blocked").length;
      return `Felix and Fern's clipboard: ${up} thumbs up and ${down} thumbs down among the newest ratings`
        + (blocked ? `, ${blocked} on blocked questions, so check whether the block was right.` : ". Every thumbs down comes with the visitor's reason.");
    },
    tracing() {
      const state = document.querySelector("#tracing .tracing-facts li b")?.textContent.trim() || "unknown";
      const traces = document.querySelectorAll("#tracing table.traces tbody tr").length;
      return `My LangSmith notes: tracing is ${state.toLowerCase()}, ${plural(traces, "recent trace")} on file. Each links straight to LangSmith.`;
    },
    resume() {
      const index = [...document.querySelectorAll("#resume p")].map((item) => item.textContent.trim()).join(" ");
      return `From my resume file: ${index}`;
    },
    certificates() {
      const pending = document.querySelectorAll("#certificates .review").length;
      const published = document.querySelectorAll("#certificates .cert-admin li").length;
      return `My certificate notes: ${plural(published, "certificate")} published, ${pending} waiting for your review.`;
    },
  };

  // Clicking a section: the Admin agent pulls out his notes on it (once every few seconds).
  const SECTIONS = [
    ["#stats", "stats", ["desk", "notes"]],
    ["#messages", "messages", ["mail"]],
    ["#feedback", "feedback", ["desk", "notes"]],
    ["#tracing", "tracing", ["desk", "notes"]],
    ["#chats", "chats", ["desk", "notes"]],
    ["#resume", "resume", ["desk", "notes"]],
    ["#certificates", "certificates", ["desk", "notes"]],
  ];
  const lastAct = new Map();
  SECTIONS.forEach(([selector, name, propsFor]) => {
    const section = document.querySelector(selector);
    if (!section) return;
    section.addEventListener("click", (event) => {
      if (event.target.closest("input, select, textarea, button, a, summary, form")) return;
      if (Date.now() - (lastAct.get(name) || 0) < 4000) return;
      lastAct.set(name, Date.now());
      act(propsFor[0], notesOn[name](), propsFor.slice(1));
    });
  });

  // Opening one conversation: he reads that page of his notes.
  document.getElementById("chat-log")?.addEventListener("toggle", (event) => {
    const details = event.target;
    if (!(details instanceof HTMLDetailsElement) || !details.open) return;
    const turns = details.querySelectorAll(".chat-turn").length;
    const when = details.querySelector("summary strong")?.textContent.trim() || "";
    act("desk", `Notes open on this conversation: ${plural(turns, "question")}, last at ${when}. Every answer is here for you only.`, ["notes"]);
  }, true);

  // A new conversation arriving on the live view.
  const chatLog = document.getElementById("chat-log");
  if (chatLog) {
    let known = chatLog.querySelectorAll("details").length;
    new MutationObserver(() => {
      const count = chatLog.querySelectorAll("details").length;
      if (count > known) act("mail", `A new visitor chat just came in. I've added it to my notes: ${plural(count, "conversation")} on file.`);
      known = count;
    }).observe(chatLog, { childList: true });
  }

  // Form actions: the Admin agent does the job first, then the form goes off.
  function formAct(form) {
    const action = form.getAttribute("action") || "";
    if (action === "/admin/resume") {
      const file = form.querySelector("input[type=file]")?.files?.[0]?.name || "the new resume";
      return ["filing", `Filing ${file} in the cabinet and asking the team to re-index. Visitors see the “coming soon” page until it's done.`];
    }
    if (/\/approve$/.test(action)) return ["approve", "Stamped APPROVED. This certificate goes up on the site now."];
    if (/\/reject$/.test(action)) return ["reject", "Stamped REJECTED. It stays off the site."];
    if (action === "/admin/certificates/extract") return ["scan", "Magnifier out: scanning the current resume PDF for certificates. Anything new waits for your approval."];
    if (action === "/admin/certificates") return ["pin", "Pinning the new certificate to the board and publishing it."];
    if (action === "/admin/logout") return ["goodbye", "Signing you out, Priyojit. I'll lock the office behind you. Goodbye!"];
    return null;
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.dataset.marcusDone) return;
    const plan = formAct(form);
    if (!plan) return;
    event.preventDefault();
    act(plan[0], plan[1]);
    form.dataset.marcusDone = "1";
    const submitter = event.submitter;
    if (submitter) submitter.disabled = true;
    setTimeout(() => form.submit(), REDUCED ? 250 : 1100);
  });

  // Minimise / show again (the panel sits over the page on small screens).
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "office-toggle";
  const label = () => {
    const minimised = office.classList.contains("is-minimised");
    toggle.textContent = minimised ? "Admin agent ▴" : "–";
    toggle.setAttribute("aria-label", minimised ? "Show the Admin agent" : "Minimise the Admin agent");
    toggle.setAttribute("aria-expanded", String(!minimised));
  };
  toggle.addEventListener("click", () => {
    office.classList.toggle("is-minimised");
    label();
  });
  office.append(toggle);
  label();

  // A successful sign-in: a "Welcome back, sir!" banner and confetti.
  function celebrate() {
    const banner = document.createElement("div");
    banner.className = "welcome-banner";
    banner.setAttribute("role", "status");
    banner.textContent = "🎉 Welcome back, sir! 🎉";
    const confetti = document.createElement("div");
    confetti.className = "confetti";
    confetti.setAttribute("aria-hidden", "true");
    if (!REDUCED) {
      for (let index = 0; index < 36; index += 1) {
        const piece = document.createElement("span");
        piece.className = `confetti-piece confetti-${index % 6}`;
        piece.style.left = `${(index * 37) % 100}%`;
        piece.style.animationDelay = `${(index % 9) * 0.12}s`;
        piece.style.animationDuration = `${2.2 + (index % 5) * 0.35}s`;
        confetti.append(piece);
      }
    }
    document.body.append(banner, confetti);
    setTimeout(() => banner.classList.add("is-leaving"), 4200);
    setTimeout(() => { banner.remove(); confetti.remove(); }, 5200);
  }

  // Arrival: a celebration after signing in, then today's notes.
  if (office.hasAttribute("data-welcome")) {
    celebrate();
    act("welcome", line?.textContent || "");
    setTimeout(() => act("desk", notesOn.stats(), ["notes"]), REDUCED ? 1500 : 3800);
  } else {
    setTimeout(() => act("desk", notesOn.stats(), ["notes"]), 600);
  }
})();
