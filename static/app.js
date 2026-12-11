const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatMessages = document.querySelector("#chat-messages");
const faqList = document.querySelector("#faq-list");
const callUsage = document.querySelector("#call-usage");
const contactForm = document.querySelector("#contact-form");
let activeSpeechButton;

function animateHeroIntro() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const lines = [...document.querySelectorAll(".hero-typed")];
  const overview = document.querySelector(".hero-overview");
  if (!lines.length || !overview) return;

  let delay = 180;
  for (const line of lines) {
    const steps = Array.from(line.textContent.trim()).length;
    const duration = Math.max(650, steps * 38);
    line.style.setProperty("--typing-steps", steps);
    line.style.setProperty("--typing-duration", `${duration}ms`);
    line.style.setProperty("--typing-delay", `${delay}ms`);
    delay += duration + 180;
  }
  overview.style.setProperty("--overview-delay", `${delay}ms`);
  document.documentElement.classList.add("hero-typing-enabled");
}

animateHeroIntro();

const mobileDisclosureQuery = window.matchMedia("(max-width: 700px)");
document.querySelectorAll("[data-mobile-disclosure]").forEach((container) => {
  const button = document.querySelector(`[aria-controls="${container.id}"]`);
  if (!button) return;

  const items = [...container.querySelectorAll("[data-disclosure-item]")];
  const previewCount = Number(container.dataset.previewCount);
  const label = button.querySelector(".disclosure-label");
  const icon = button.querySelector(".disclosure-icon");

  function updateDisclosure() {
    const expanded = button.getAttribute("aria-expanded") === "true";
    const isMobile = mobileDisclosureQuery.matches;
    button.hidden = !isMobile;
    if (!isMobile) button.setAttribute("aria-expanded", "true");
    items.forEach((item, index) => {
      item.hidden = isMobile && !expanded && index >= previewCount;
    });
    if (label) {
      label.textContent = isMobile && !expanded ? button.dataset.moreLabel : button.dataset.lessLabel;
    }
    if (icon) icon.textContent = isMobile && !expanded ? "+" : "−";
  }

  button.addEventListener("click", () => {
    button.setAttribute(
      "aria-expanded",
      String(button.getAttribute("aria-expanded") !== "true"),
    );
    updateDisclosure();
  });
  mobileDisclosureQuery.addEventListener("change", updateDisclosure);
  updateDisclosure();
});

function addMessage(text, role, error = false) {
  const message = document.createElement("div");
  message.className = `chat-message ${role}-message${error ? " is-error" : ""}`;
  const content = document.createElement("div");
  content.className = "message-content";
  content.textContent = text;
  message.append(content);
  if (role === "assistant" && "speechSynthesis" in window) {
    const speechButton = document.createElement("button");
    speechButton.className = "speech-button";
    speechButton.type = "button";
    speechButton.textContent = "▶ Listen";
    speechButton.setAttribute("aria-label", "Read answer aloud");
    speechButton.addEventListener("click", () => speak(content.textContent || "", speechButton));
    message.append(speechButton);
  }
  chatMessages.append(message);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

function speak(text, button) {
  if (!("speechSynthesis" in window)) return;
  if (activeSpeechButton === button && window.speechSynthesis.speaking) {
    window.speechSynthesis.cancel();
    button.textContent = "▶ Listen";
    activeSpeechButton = undefined;
    return;
  }
  window.speechSynthesis.cancel();
  if (activeSpeechButton) activeSpeechButton.textContent = "▶ Listen";
  const utterance = new SpeechSynthesisUtterance(text.replace(/\[S\d+\]/g, ""));
  utterance.lang = "en-IN";
  utterance.rate = 0.96;
  utterance.onend = () => {
    button.textContent = "▶ Listen";
    activeSpeechButton = undefined;
  };
  utterance.onerror = () => {
    button.textContent = "▶ Listen";
    activeSpeechButton = undefined;
  };
  activeSpeechButton = button;
  button.textContent = "■ Stop";
  window.speechSynthesis.speak(utterance);
}

document.querySelectorAll(".speech-button").forEach((button) => {
  const text = button.closest(".chat-message").querySelector(".message-content, p").textContent;
  button.addEventListener("click", () => speak(text, button));
});

const dailyUsage = document.querySelector("#daily-usage");
const chatOffline = document.querySelector("#chat-offline");

// Shut the chatbot down for everyone once today's site-wide LLM budget is used.
function setChatbotAvailable(available, message) {
  if (available) return;
  chatOffline.hidden = false;
  // Animated "sleeping agent": breathing avatar with drifting z's.
  const sleeper = document.createElement("span");
  sleeper.className = "sleeping-agent";
  sleeper.setAttribute("aria-hidden", "true");
  const face = document.createElement("span");
  face.className = "sleeping-face";
  face.append(document.createElement("i"), document.createElement("i"));
  const zs = document.createElement("span");
  zs.className = "sleeping-z";
  ["z", "Z", "z"].forEach((letter) => {
    const z = document.createElement("b");
    z.textContent = letter;
    zs.append(z);
  });
  sleeper.append(face, zs);
  const text = document.createElement("span");
  text.textContent = message ||
    "Today's LLM limit for this assistant has been exceeded. Please contact Priyojit directly for any details.";
  chatOffline.replaceChildren(sleeper, text);
  chatInput.disabled = true;
  const until = /until (.+? IST, \d+ \w+)/.exec(text.textContent);
  chatInput.placeholder = until
    ? `The assistant is paused until ${until[1]}`
    : "The assistant is paused until the daily reset";
  chatForm.querySelector("button").disabled = true;
  faqList.querySelectorAll("button").forEach((button) => { button.disabled = true; });
}

function updateCallUsage(status) {
  callUsage.textContent = `${status.remaining} of ${status.limit} questions left this session`;
  if (typeof status.daily_limit === "number" && status.daily_limit > 0) {
    const reset = status.daily_resets_label ? ` · resets ${status.daily_resets_label}` : "";
    dailyUsage.textContent = `${status.daily_remaining} of ${status.daily_limit} site-wide calls left today${reset}`;
    if (status.daily_resets_at) dailyUsage.title = `Daily limit resets at ${status.daily_resets_label} (India Standard Time)`;
  }
  if (status.chatbot_available === false) {
    setChatbotAvailable(false, status.unavailable_message);
  }
}

fetch("/api/session")
  .then((response) => response.json())
  .then(updateCallUsage)
  .catch(() => {
    callUsage.textContent = "5 questions per session";
  });

fetch("/api/models")
  .then((response) => {
    if (!response.ok) throw new Error("Unable to load model information.");
    return response.json();
  })
  .then((models) => {
    const modelInfo = document.querySelector("#chat-models");
    modelInfo.replaceChildren();
    const provider = document.createElement("span");
    provider.textContent = `${models.provider} · ${models.llm_free && models.embedding_free ? "free models" : "configured models"}`;
    const llm = document.createElement("span");
    llm.textContent = `LLM: ${models.llm_model}`;
    const embedding = document.createElement("span");
    embedding.textContent = `Embeddings: ${models.embedding_model} · ${models.embedding_dimensions.toLocaleString()} dimensions`;
    modelInfo.append(provider, llm, embedding);
  })
  .catch(() => {});

// Links inside answers come from the model, so they are only rendered as links
// when they point somewhere trusted: Priyojit's profiles or an approved
// certificate site. Anything else is shown as plain text.
const TRUSTED_LINK_HOSTS = new Set(["linkedin.com", "www.linkedin.com", "github.com", "www.github.com"]);
const certificateHosts = new Set();

// The only same-site path an answer may link to: the resume PDF download.
const INTERNAL_LINKS = new Set(["/api/resume/download"]);

function safeExternalUrl(raw) {
  if (INTERNAL_LINKS.has(raw)) return raw;
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || parsed.username || parsed.password) return null;
  const host = parsed.hostname.toLowerCase();
  if (!TRUSTED_LINK_HOSTS.has(host) && !certificateHosts.has(host)) return null;
  return `https://${host}${parsed.pathname}${parsed.search}${parsed.hash}`;
}

// Citation links always point at this site's own page route, rebuilt from the
// page number instead of trusting a URL from the response.
// Citations open the built-in PDF viewer at the cited page; `q` is the text to
// find and highlight there: the retrieved passage when the server sent one,
// otherwise the sentence the citation is attached to (matched fuzzily).
function citationPath(source, claim = "") {
  const page = Number(source.page);
  if (!(Number.isInteger(page) && page >= 1 && page <= 999)) return null;
  const params = new URLSearchParams({ page: String(page) });
  const quote = typeof source.quote === "string" && source.quote.trim() ? source.quote : claim;
  const text = quote.replace(/[*`_#>]/g, " ").replace(/\[S\d+\]/g, " ").replace(/\s+/g, " ").trim();
  if (text) params.set("q", text.slice(0, 400));
  return `/resume/viewer?${params}`;
}

function appendInlineMarkdown(container, text, sourceMap) {
  const pattern = /(\[([^\]]+)\]\((https?:\/\/[^)\s]+|\/api\/resume\/download)\))|(\[S\d+\])|(\*\*[^*]+\*\*)|(\*[^*]+\*)|(`[^`]+`)/g;
  let cursor = 0;
  let claimStart = 0; // the claim a citation backs: text since the previous citation
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    container.append(document.createTextNode(text.slice(cursor, index)));
    if (match[4]) {
      const sourceId = match[4].slice(1, -1);
      const source = sourceMap.get(sourceId);
      const claim = text.slice(claimStart, index);
      claimStart = index + match[0].length;
      const path = source ? citationPath(source, claim) : null;
      if (path) {
        const link = document.createElement("a");
        link.className = "citation-link";
        link.href = path;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.title = `${sourceId} · Resume page ${source.page}`;
        link.setAttribute("aria-label", `Open citation ${sourceId} on resume page ${source.page} in the resume viewer (new tab)`);
        link.textContent = "↗";
        container.append(link);
      } else {
        container.append(document.createTextNode(match[4]));
      }
    } else if (match[1]) {
      const href = safeExternalUrl(match[3]);
      if (href) {
        const link = document.createElement("a");
        link.href = href;
        link.target = "_blank";
        link.rel = "noopener noreferrer nofollow";
        link.textContent = match[2];
        container.append(link);
      } else {
        container.append(document.createTextNode(match[2]));
      }
    } else if (match[5]) {
      const strong = document.createElement("strong");
      strong.textContent = match[5].slice(2, -2);
      container.append(strong);
    } else if (match[6]) {
      const emphasis = document.createElement("em");
      emphasis.textContent = match[6].slice(1, -1);
      container.append(emphasis);
    } else if (match[7]) {
      const code = document.createElement("code");
      code.textContent = match[7].slice(1, -1);
      container.append(code);
    }
    cursor = index + match[0].length;
  }
  container.append(document.createTextNode(text.slice(cursor)));
}

function renderMarkdown(container, text, sources = []) {
  const sourceMap = new Map(sources.map((source) => [source.id, source]));
  container.replaceChildren();
  const lines = text.split(/\r?\n/);
  let paragraph = [];
  let index = 0;

  function flushParagraph() {
    if (!paragraph.length) return;
    const element = document.createElement("p");
    appendInlineMarkdown(element, paragraph.join(" "), sourceMap);
    container.append(element);
    paragraph = [];
  }

  while (index < lines.length) {
    const line = lines[index];
    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    const unordered = line.match(/^\s*[-*]\s+(.+)$/);
    const ordered = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (!line.trim()) {
      flushParagraph();
      index += 1;
    } else if (heading) {
      flushParagraph();
      const element = document.createElement(`h${heading[1].length + 2}`);
      appendInlineMarkdown(element, heading[2], sourceMap);
      container.append(element);
      index += 1;
    } else if (unordered || ordered) {
      flushParagraph();
      const list = document.createElement(unordered ? "ul" : "ol");
      while (index < lines.length) {
        const item = lines[index].match(
          unordered ? /^\s*[-*]\s+(.+)$/ : /^\s*\d+[.)]\s+(.+)$/,
        );
        if (!item) break;
        const listItem = document.createElement("li");
        appendInlineMarkdown(listItem, item[1], sourceMap);
        list.append(listItem);
        index += 1;
      }
      container.append(list);
    } else {
      paragraph.push(line.trim());
      index += 1;
    }
  }
  flushParagraph();
}

const STEP_LABELS = {
  guardrails: "Safety check",
  scope: "Scope",
  cache: "Cache",
  search: "Search",
  evidence: "Evidence",
  draft: "Draft",
  verify: "Verify",
};

// Collapsible "Agent thought process" trace: the steps the agent took (checks,
// searches, evidence, citation verification), not the model's raw reasoning.
function addThoughtStep(messageElement, step) {
  let details = messageElement.querySelector(".thought-process");
  if (!details) {
    details = document.createElement("details");
    details.className = "thought-process";
    const summary = document.createElement("summary");
    summary.textContent = "Agent thought process";
    details.append(summary, document.createElement("ol"));
    messageElement.querySelector(".message-content").before(details);
  }
  const item = document.createElement("li");
  const label = document.createElement("strong");
  label.textContent = `${STEP_LABELS[step.stage] || step.stage}: `;
  item.append(label, document.createTextNode(step.detail));
  details.querySelector("ol").append(item);
}

// HTTP 429 / "overloaded": the small (512 MB) server shed load. The question
// was not counted, so keep it in the input and offer a retry after a countdown.
function showOverloaded(pending, content, question, message, seconds) {
  pending.classList.add("is-busy");
  content.textContent = message;
  const countdown = document.createElement("p");
  countdown.className = "retry-countdown";
  content.after(countdown);
  const sendButton = chatForm.querySelector("button");
  chatInput.value = question;
  chatInput.disabled = false;
  sendButton.disabled = true;
  let remaining = Math.max(1, Math.round(seconds));
  const tick = () => {
    if (remaining <= 0) {
      clearInterval(timer);
      countdown.textContent = "Ready — press Send to try again.";
      sendButton.disabled = !chatOffline.hidden;
      return;
    }
    countdown.textContent = `You can retry in ${remaining}s.`;
    remaining -= 1;
  };
  const timer = setInterval(tick, 1000);
  tick();
}

async function askQuestion(question) {
  addMessage(question, "user");
  const pending = addMessage("Thinking…", "assistant");
  const content = pending.querySelector(".message-content");
  const sendButton = chatForm.querySelector("button");
  sendButton.disabled = true;
  chatInput.disabled = true;

  try {
    await fetch("/api/session");
    await new Promise((resolve, reject) => {
      const address = new URL("/api/chat/stream", window.location.href);
      address.protocol = address.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(address);
      let streamedText = "";
      let settled = false;
      const fail = (message) => {
        if (settled) return;
        settled = true;
        reject(new Error(message || "The assistant could not answer right now."));
      };

      socket.addEventListener("open", () => {
        socket.send(JSON.stringify({ question }));
      });
      socket.addEventListener("message", (event) => {
        let payload;
        try {
          payload = JSON.parse(event.data);
        } catch {
          fail("The assistant returned an invalid response.");
          socket.close();
          return;
        }
        if (payload.type === "queued") {
          content.textContent = payload.position > 0
            ? `You're #${payload.position + 1} in the queue…`
            : "Thinking…";
        } else if (payload.type === "step") {
          addThoughtStep(pending, payload);
          if (!streamedText) content.textContent = `${payload.detail}`;
        } else if (payload.type === "token") {
          // Render as it streams (bold, bullets, links); citation markers become
          // clickable when the final "complete" event brings the sources.
          streamedText += payload.text;
          renderMarkdown(content, streamedText, []);
        } else if (payload.type === "complete") {
          updateCallUsage({ remaining: payload.calls_remaining, limit: 5 });
          if (!pending.querySelector(".thought-process") && payload.steps) {
            payload.steps.forEach((step) => addThoughtStep(pending, step));
          }
          renderMarkdown(content, payload.answer, payload.sources);
          settled = true;
          resolve();
          socket.close();
        } else if (payload.type === "error") {
          if (typeof payload.calls_remaining === "number") {
            updateCallUsage({ remaining: payload.calls_remaining, limit: 5 });
          }
          if (/LLM limit/.test(payload.message || "")) {
            setChatbotAvailable(false, payload.message);
          }
          if (payload.code === "overloaded") {
            settled = true;
            const error = new Error(payload.message);
            error.retryAfter = Number(payload.retry_after) || 30;
            reject(error);
            socket.close();
            return;
          }
          fail(payload.message);
          socket.close();
        }
      });
      socket.addEventListener("error", () => {
        fail("The live connection failed. Please try again.");
      });
      socket.addEventListener("close", () => {
        if (!settled) fail("The live connection closed before the answer finished.");
      });
    });
  } catch (error) {
    if (error.retryAfter) {
      showOverloaded(pending, content, question, error.message, error.retryAfter);
      return;
    }
    pending.classList.add("is-error");
    content.textContent = error.message || "The assistant could not answer right now.";
    fetch("/api/session")
      .then((response) => response.json())
      .then(updateCallUsage)
      .catch(() => {});
  } finally {
    const offline = !chatOffline.hidden;
    const coolingDown = pending.classList.contains("is-busy");
    sendButton.disabled = offline || coolingDown;
    chatInput.disabled = offline;
    if (!offline) chatInput.focus();
    fetch("/api/session")
      .then((response) => response.json())
      .then(updateCallUsage)
      .catch(() => {});
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }
}

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = chatInput.value.trim();
  if (!question || chatInput.disabled) return;
  chatInput.value = "";
  askQuestion(question);
});

contactForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!contactForm.reportValidity()) return;
  const formData = new FormData(contactForm);
  const name = String(formData.get("name") || "").trim();
  const email = String(formData.get("email") || "").trim();
  const message = String(formData.get("message") || "").trim();
  const note = document.querySelector("#contact-form-note");
  const submit = contactForm.querySelector("button[type=submit]");
  submit.disabled = true;
  note.textContent = "Sending…";
  fetch("/api/contact", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, email, message }),
  })
    .then(async (response) => {
      const payload = await response.json().catch(() => ({}));
      if (response.status === 429 && payload.code === "overloaded") {
        throw new Error(payload.detail);
      }
      if (!response.ok) {
        throw new Error(
          typeof payload.detail === "string"
            ? payload.detail
            : "Please check the form fields and try again.",
        );
      }
      note.textContent = payload.message;
      contactForm.reset();
    })
    .catch((error) => {
      note.textContent = error.message || "Your message could not be sent right now.";
    })
    .finally(() => {
      submit.disabled = false;
    });
});

faqList.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button || chatInput.disabled) return;
  chatInput.value = button.textContent.replace("↗", "").trim();
  chatForm.requestSubmit();
});

fetch("/api/faqs")
  .then((response) => {
    if (!response.ok) throw new Error("Unable to load suggested questions.");
    return response.json();
  })
  .then(({ items }) => {
    faqList.replaceChildren(...items.map((item) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "faq-button";
      button.append(document.createTextNode(item.question));
      const arrow = document.createElement("span");
      arrow.textContent = "↗";
      button.append(arrow);
      return button;
    }));
  })
  .catch(() => {});

// Certifications: approved entries from the admin panel, each with a small icon
// the server fetched from the certificate URL (served same-origin).
fetch("/api/certificates")
  .then((response) => (response.ok ? response.json() : { items: [] }))
  .then(({ items }) => {
    if (!items || !items.length) return; // keep the static fallback list
    const list = document.querySelector("#cert-list");
    // Approved certificate sites become trusted hosts for links in answers.
    for (const item of items) {
      try {
        const url = new URL(item.url);
        if (url.protocol === "https:") certificateHosts.add(url.hostname.toLowerCase());
      } catch {
        // ignore malformed entries
      }
    }
    list.replaceChildren(...items.filter((item) => safeExternalUrl(item.url)).map((item) => {
      const link = document.createElement("a");
      link.className = "cert-item";
      link.href = safeExternalUrl(item.url);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.title = `${item.name} · ${item.issuer}`;
      const icon = document.createElement("img");
      icon.src = item.icon;
      icon.alt = "";
      icon.width = 16;
      icon.height = 16;
      icon.loading = "lazy";
      icon.decoding = "async";
      link.append(icon, document.createTextNode(item.name));
      return link;
    }));
  })
  .catch(() => {});

// Mouse-style scroll cue (desktop pointers only; hidden on touch devices by CSS).
const scrollCue = document.querySelector(".scroll-cue");
if (scrollCue) {
  scrollCue.addEventListener("click", (event) => {
    event.preventDefault();
    const target = document.querySelector(scrollCue.getAttribute("href"));
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (target) target.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
  });
  const hideCue = () => scrollCue.classList.toggle("is-hidden", window.scrollY > 80);
  window.addEventListener("scroll", hideCue, { passive: true });
  hideCue();
}

// Sticky header: compact once scrolled, slides away while scrolling down,
// comes back as soon as the visitor scrolls up (or tabs into it).
const siteHeader = document.querySelector(".site-header");
if (siteHeader) {
  let lastY = window.scrollY;
  let ticking = false;
  const updateHeader = () => {
    ticking = false;
    const y = Math.max(window.scrollY, 0);
    const delta = y - lastY;
    siteHeader.classList.toggle("is-scrolled", y > 24);
    if (y < 120) {
      siteHeader.classList.remove("is-collapsed");
    } else if (delta > 6) {
      siteHeader.classList.add("is-collapsed");
    } else if (delta < -6) {
      siteHeader.classList.remove("is-collapsed");
    }
    if (Math.abs(delta) > 6 || y < 120) lastY = y;
  };
  window.addEventListener("scroll", () => {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(updateHeader);
    }
  }, { passive: true });
  updateHeader();
}

// Admin sign-in popup. The header lock icon and the footer link open a dialog
// instead of a separate page; without JavaScript (or <dialog> support) they
// still go to /admin, which has its own sign-in form.
const loginDialog = document.querySelector("#admin-login-dialog");
const loginForm = document.querySelector("#admin-login-form");
if (loginDialog && loginForm && typeof loginDialog.showModal === "function") {
  const loginError = document.querySelector("#admin-login-error");
  const loginCsrf = document.querySelector("#admin-login-csrf");
  const loginUser = document.querySelector("#admin-login-username");
  const loginSubmit = loginForm.querySelector("button[type='submit']");
  let opener = null;

  const showLoginError = (text) => { loginError.textContent = text; };
  const closeLogin = () => {
    loginDialog.close();
    if (opener) opener.focus();
  };

  const signedInPanel = document.querySelector("#admin-login-signed-in");
  const loginTitle = document.querySelector("#admin-login-title");

  // The popup always opens on this page; problems are shown inside it.
  const openLogin = async (event) => {
    event.preventDefault();
    opener = event.currentTarget;
    showLoginError("");
    loginForm.reset();
    loginCsrf.value = "";
    signedInPanel.hidden = true;
    loginForm.hidden = false;
    loginTitle.textContent = "Admin sign in";
    loginSubmit.disabled = true;
    if (!loginDialog.open) loginDialog.showModal();
    loginUser.focus();
    try {
      const response = await fetch("/admin/session", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        showLoginError(
          response.status === 404
            ? "Admin sign-in isn't set up on this site."
            : "Sign in is unavailable right now. Please try again.",
        );
        return;
      }
      const session = await response.json();
      if (session.signed_in) {
        loginForm.hidden = true;
        signedInPanel.hidden = false;
        loginTitle.textContent = "Admin";
        signedInPanel.querySelector("a").focus();
        return;
      }
      loginCsrf.value = session.csrf;
      loginSubmit.disabled = false;
    } catch {
      showLoginError("Couldn't reach the server. Please try again.");
    }
  };

  document.querySelectorAll("[data-admin-login]").forEach((link) => {
    link.addEventListener("click", openLogin);
  });
  document.querySelector("#admin-login-close").addEventListener("click", closeLogin);
  // Click on the dimmed backdrop (outside the form) closes the popup.
  loginDialog.addEventListener("click", (event) => {
    if (event.target === loginDialog) closeLogin();
  });

  loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!loginForm.reportValidity()) return;
    loginSubmit.disabled = true;
    showLoginError("");
    try {
      const response = await fetch("/admin/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { Accept: "application/json" },
        body: new URLSearchParams(new FormData(loginForm)),
      });
      const result = await response.json().catch(() => ({}));
      if (response.ok && result.ok) {
        window.location.assign("/admin");
        return;
      }
      showLoginError(
        typeof result.error === "string" ? result.error : "Sign in failed. Please try again.",
      );
      loginForm.querySelector("#admin-login-password").value = "";
    } catch {
      showLoginError("Couldn't reach the server. Please try again.");
    } finally {
      loginSubmit.disabled = false;
    }
  });
}

// Auto-update: when a new version is deployed while this tab is open, reload so
// the visitor gets the new site (the server then clears the old cache and
// cookies). Checks every 5 minutes and whenever the tab becomes visible again.
// It never reloads mid-conversation or while something is being typed; then it
// shows a small "Refresh" notice instead.
(() => {
  const CHECK_EVERY_MS = 5 * 60 * 1000;
  let loadedCommit = null;
  let notified = false;

  const fetchCommit = async () => {
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      if (!response.ok) return null;
      const body = await response.json();
      return typeof body.commit === "string" && body.commit ? body.commit : null;
    } catch {
      return null;
    }
  };

  const isBusy = () => {
    if (document.querySelector(".user-message")) return true; // chat in progress
    if (document.querySelector("dialog[open]")) return true;
    return [...document.querySelectorAll("input:not([type=hidden]), textarea")]
      .some((field) => field.value.trim() !== "");
  };

  const showRefreshNotice = () => {
    if (notified) return;
    notified = true;
    const notice = document.createElement("div");
    notice.className = "update-notice";
    notice.setAttribute("role", "status");
    notice.append(document.createTextNode("This site was just updated. "));
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Refresh";
    button.addEventListener("click", () => window.location.reload());
    notice.append(button);
    document.body.append(notice);
  };

  const check = async () => {
    const commit = await fetchCommit();
    if (!commit) return;
    if (loadedCommit === null) {
      loadedCommit = commit;
      return;
    }
    if (commit === loadedCommit) return;
    if (isBusy()) showRefreshNotice();
    else window.location.reload();
  };

  check();
  setInterval(check, CHECK_EVERY_MS);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") check();
  });
})();
