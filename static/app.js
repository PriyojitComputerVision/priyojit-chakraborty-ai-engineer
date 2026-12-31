const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatMessages = document.querySelector("#chat-messages");
const faqList = document.querySelector("#faq-list");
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
  if (role === "assistant" || role === "user") {
    message.classList.add("has-figure");
    message.prepend(cartoonFigure(role === "assistant" ? "agent" : "visitor"));
    setMood(message, role === "assistant" ? "happy" : "asking");
  }
  if (role === "assistant" && "speechSynthesis" in window) {
    const speechButton = document.createElement("button");
    speechButton.className = "speech-button";
    speechButton.type = "button";
    speechButton.textContent = "▶ Listen";
    speechButton.setAttribute("aria-label", "Read answer aloud");
    speechButton.addEventListener("click", () => speak(spokenText(content), speechButton));
    message.append(speechButton);
  }
  if (role === "assistant") message.append(copyButton(content));
  chatMessages.append(message);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

// A small cartoon person beside each message: the visitor asking, and the
// assistant thinking, talking, smiling, or angry when a request is refused.
const SVG_NS = "http://www.w3.org/2000/svg";

function svgPart(tag, attributes, className) {
  const node = document.createElementNS(SVG_NS, tag);
  Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, value));
  if (className) node.setAttribute("class", className);
  return node;
}

function cartoonFigure(kind) {
  const figure = document.createElement("span");
  figure.className = `cartoon cartoon-${kind}`;
  if (kind === "agent" && document.documentElement.dataset.persona === "female") figure.classList.add("is-female");
  figure.setAttribute("aria-hidden", "true");
  const svg = svgPart("svg", { viewBox: "0 0 48 52", width: "36", height: "39" });
  const parts = [
    svgPart("path", { d: "M7 52 C7 41 15 37 24 37 C33 37 41 41 41 52 Z" }, "cartoon-shirt"),
    svgPart("path", { d: "M20 37 L24 43 L28 37 Z" }, "cartoon-collar"),
    svgPart("rect", { x: "20.5", y: "30", width: "7", height: "8", rx: "2" }, "cartoon-skin"),
    svgPart("circle", { cx: "12.6", cy: "22", r: "2.6" }, "cartoon-skin"),
    svgPart("circle", { cx: "35.4", cy: "22", r: "2.6" }, "cartoon-skin"),
    ...(kind === "agent" || kind === "feedback"
      ? [svgPart("path", { d: "M11.5 21 C10 8.5 18 4.5 24 5 C30 4.5 38 8.5 36.5 21 L38.5 37 C35.5 39 32 38 30.5 34.5 L17.5 34.5 C16 38 12.5 39 9.5 37 Z" }, "cartoon-hair cartoon-hair-long")]
      : []),
    svgPart("ellipse", { cx: "24", cy: "21", rx: "11", ry: "12" }, "cartoon-skin cartoon-head"),
    svgPart("ellipse", { cx: "24", cy: "21", rx: "11", ry: "12" }, "cartoon-flush"),
    svgPart("path", { d: kind === "agent"
      ? "M13 20 C11.5 9 19 6.5 25 7 C32 7.5 37 12 35 20 C33.5 15.5 29 13 24.5 13.5 C20 13.5 16 15.5 13 20 Z"
      : "M13 19 C12 10 18 6 24 7 C27 5 34 8 35.5 13 C36 16 35.5 18 35 20 C33 16 30 14.5 27 15 C24 12.5 17 14 13 19 Z" }, "cartoon-hair"),
    svgPart("circle", { cx: "18", cy: "26.5", r: "1.8" }, "cartoon-cheek"),
    svgPart("circle", { cx: "30", cy: "26.5", r: "1.8" }, "cartoon-cheek"),
    svgPart("path", { d: "M17.5 17.6 L22 17.6" }, "cartoon-brow brow-left"),
    svgPart("path", { d: "M26 17.6 L30.5 17.6" }, "cartoon-brow brow-right"),
  ];
  const eyes = svgPart("g", {}, "cartoon-eyes");
  eyes.append(svgPart("circle", { cx: "20", cy: "21.5", r: "1.5" }), svgPart("circle", { cx: "28", cy: "21.5", r: "1.5" }));
  if (kind === "agent" || kind === "feedback") {
    eyes.append(svgPart("path", { d: "M18.2 20.2 L17 19.2 M19.4 19.7 L18.9 18.5 M29.8 20.2 L31 19.2 M28.6 19.7 L29.1 18.5" }, "cartoon-lashes"));
    parts.push(
      svgPart("circle", { cx: "12.6", cy: "25.6", r: "1.1" }, "cartoon-earring"),
      svgPart("circle", { cx: "35.4", cy: "25.6", r: "1.1" }, "cartoon-earring"),
    );
  }
  parts.push(
    eyes,
    svgPart("path", { d: "M20.5 26.5 Q24 30 27.5 26.5" }, "cartoon-mouth mouth-smile"),
    svgPart("ellipse", { cx: "24", cy: "27.6", rx: "2.3", ry: "1.7" }, "cartoon-mouth mouth-talk"),
    svgPart("path", { d: "M21 29 Q24 25.8 27 29" }, "cartoon-mouth mouth-frown"),
    svgPart("path", { d: "M22 27.8 Q24.5 26.6 26.8 27.4" }, "cartoon-mouth mouth-hmm"),
  );
  if (kind === "agent") {
    // Headset: marks the assistant apart from the visitor.
    parts.push(
      svgPart("path", { d: "M12 22 C11 8 37 8 36 22" }, "cartoon-headset"),
      svgPart("path", { d: "M12.6 24 C13 30 17 31.5 20.5 30.5" }, "cartoon-headset"),
      svgPart("circle", { cx: "21", cy: "30.4", r: "1.2" }, "cartoon-mic"),
    );
    const steam = svgPart("g", {}, "cartoon-steam");
    steam.append(
      svgPart("path", { d: "M8 12 q-2 -3 0 -6 q2 -3 0 -6" }),
      svgPart("path", { d: "M40 12 q2 -3 0 -6 q-2 -3 0 -6" }),
    );
    const dots = svgPart("g", {}, "cartoon-dots");
    dots.append(
      svgPart("circle", { cx: "36", cy: "6", r: "1.6" }),
      svgPart("circle", { cx: "41", cy: "4", r: "2" }),
      svgPart("circle", { cx: "46", cy: "2.4", r: "1.6" }),
    );
    const nightcap = svgPart("g", {}, "cartoon-nightcap");
    nightcap.append(
      svgPart("path", { d: "M12.5 16.5 C13.5 6.5 28 3.5 34.5 8 C39.5 11.5 42.5 18 45 23.5 L42 24 C39.5 18.5 36.5 15 34 15.5 C29 14 20 14.2 12.5 16.5 Z" }, "nightcap-cloth"),
      svgPart("path", { d: "M12 16.8 C18.5 13.6 29.5 13.6 36 16.4" }, "nightcap-band"),
      svgPart("circle", { cx: "44", cy: "24.6", r: "2.7" }, "nightcap-pom"),
    );
    const bulb = svgPart("g", {}, "cartoon-bulb");
    bulb.append(
      svgPart("path", { d: "M41 -5 L41 -8 M35.5 -2.5 L33.5 -4.5 M46.5 -2.5 L48.5 -4.5 M33.5 3 L31 3 M48.5 3 L51 3" }, "bulb-rays"),
      svgPart("circle", { cx: "41", cy: "3", r: "4.2" }, "bulb-glass"),
      svgPart("rect", { x: "39.2", y: "6.6", width: "3.6", height: "2.6", rx: ".6" }, "bulb-base"),
    );
    // Down with a fever (the agent failed): ice pack, thermometer, sweat.
    const fever = svgPart("g", {}, "cartoon-fever");
    fever.append(
      svgPart("path", { d: "M14.5 10.5 C17 6.5 31 6.5 33.5 10.5 L32 13.5 C28 11.8 20 11.8 16 13.5 Z" }, "fever-icepack"),
      svgPart("path", { d: "M22 7.6 L26 7.6" }, "fever-icepack-cap"),
      svgPart("path", { d: "M26.5 28.2 L36.5 33.6" }, "fever-thermometer"),
      svgPart("circle", { cx: "37.4", cy: "34.1", r: "1.6" }, "fever-bulb"),
      svgPart("path", { d: "M38.5 14 q-1.6 2.6 0 3.6 q1.6 -1 0 -3.6 Z M10 17 q-1.4 2.2 0 3.1 q1.4 -.9 0 -3.1 Z" }, "fever-sweat"),
    );
    parts.push(steam, dots, bulb, nightcap, fever, ...agentGestures());
  } else if (kind === "postman") {
    // Postal cap, satchel strap and bag, and the visitor's letter in hand.
    parts.push(
      svgPart("path", { d: "M12.5 15 C13 7.5 35 7.5 35.5 15 Z" }, "postman-cap"),
      svgPart("path", { d: "M11 15.5 L37 15.5 L35.5 17.8 L12.5 17.8 Z" }, "postman-peak"),
      svgPart("path", { d: "M21 11.2 L27 11.2" }, "postman-badge"),
      svgPart("path", { d: "M16 38 L33 51" }, "postman-strap"),
      svgPart("rect", { x: "29", y: "44", width: "11", height: "8", rx: "1.6" }, "postman-bag"),
    );
    const letter = svgPart("g", {}, "postman-letter");
    letter.append(
      svgPart("rect", { x: "37", y: "28", width: "10", height: "7", rx: ".8" }, "letter-paper"),
      svgPart("path", { d: "M37.4 28.4 L42 32 L46.6 28.4" }, "letter-flap"),
    );
    parts.push(letter);
  } else if (kind === "cop") {
    parts.push(
      svgPart("path", { d: "M12 15 C13 7 35 7 36 15 Z" }, "cop-cap"),
      svgPart("path", { d: "M10.5 15.5 L37.5 15.5 L35 18 L13 18 Z" }, "cop-peak"),
      svgPart("circle", { cx: "24", cy: "11.6", r: "1.6" }, "cop-badge"),
      svgPart("path", { d: "M9 52 L15 39 L19 39 L13 52 Z M39 52 L33 39 L29 39 L35 52 Z" }, "cop-vest"),
      svgPart("rect", { x: "25.5", y: "27.2", width: "5", height: "2.4", rx: "1.1" }, "cop-whistle"),
    );
    const arm = svgPart("g", {}, "cop-arm");
    arm.append(
      svgPart("path", { d: "M37 47 C41 44 42.5 39 43 33" }, "gesture-arm"),
      svgPart("circle", { cx: "43.2", cy: "30.6", r: "3" }, "gesture-hand"),
      svgPart("path", { d: "M41.4 28 L41 25.6 M43.2 27.5 L43.2 25 M45 28 L45.4 25.6" }, "gesture-finger"),
    );
    parts.push(arm);
  } else if (kind === "bouncer") {
    // Shaved head, dark glasses, earpiece, black tee and folded arms.
    parts.push(
      svgPart("path", { d: "M16.5 19.4 L22.6 19.4 L22 23.4 L17 23.4 Z M25.4 19.4 L31.5 19.4 L31 23.4 L26 23.4 Z M22.6 20 L25.4 20" }, "bouncer-shades"),
      svgPart("path", { d: "M35.6 23.5 C37.6 25.5 37.6 29 35 31.5" }, "bouncer-wire"),
      svgPart("circle", { cx: "35.6", cy: "22.6", r: "1.2" }, "bouncer-earpiece"),
      svgPart("path", { d: "M11 46 C16 42.5 32 42.5 37 46 L37 50 C32 47 16 47 11 50 Z" }, "bouncer-arms"),
      svgPart("path", { d: "M17 43.6 L22 47 M31 43.6 L26 47" }, "bouncer-fold"),
      svgPart("path", { d: "M18 40.5 L21 40.5 M27 40.5 L30 40.5" }, "bouncer-badge"),
    );
  } else if (kind === "manager") {
    // The Admin agent (the manager): navy suit with lapels, a white shirt, a red tie,
    // a pocket square and his briefcase of admin notes.
    parts.push(
      svgPart("path", { d: "M18.4 37.6 L24 49 L29.6 37.6 L27.6 37 L24 41.6 L20.4 37 Z" }, "manager-shirt"),
      svgPart("path", { d: "M23 41.2 L25 41.2 L25.8 48.4 L24 50.4 L22.2 48.4 Z" }, "manager-tie"),
      svgPart("path", { d: "M17.6 37.8 L21.6 46.6 L19 47.4 L15.4 39.4 Z M30.4 37.8 L26.4 46.6 L29 47.4 L32.6 39.4 Z" }, "manager-lapel"),
      svgPart("path", { d: "M31.6 43.4 L34.8 43.4 L34.4 45 L32 45 Z" }, "manager-pocket"),
    );
    const briefcase = svgPart("g", {}, "manager-briefcase");
    briefcase.append(
      svgPart("path", { d: "M39 44 L39 42.4 C39 41.4 43 41.4 43 42.4 L43 44" }, "briefcase-handle"),
      svgPart("rect", { x: "36", y: "44", width: "10", height: "7.6", rx: "1.2" }, "briefcase-body"),
      svgPart("path", { d: "M36 47 L46 47" }, "briefcase-seam"),
    );
    parts.push(briefcase);
  } else if (kind === "coder") {
    // Round glasses, a laptop seen from behind, hands on the keys, code floating up.
    parts.push(
      svgPart("path", { d: "M16.8 21.5 a3.2 3.2 0 1 0 6.4 0 a3.2 3.2 0 1 0 -6.4 0 M24.8 21.5 a3.2 3.2 0 1 0 6.4 0 a3.2 3.2 0 1 0 -6.4 0 M23.2 21.2 L24.8 21.2" }, "coder-glasses"),
      svgPart("path", { d: "M8 40.5 L40 40.5 L38 52 L10 52 Z" }, "coder-laptop"),
      svgPart("circle", { cx: "24", cy: "46.4", r: "1.9" }, "coder-logo"),
      svgPart("circle", { cx: "14.5", cy: "40.2", r: "2.6" }, "cartoon-skin coder-hand coder-hand-left"),
      svgPart("circle", { cx: "33.5", cy: "40.2", r: "2.6" }, "cartoon-skin coder-hand coder-hand-right"),
    );
    const bits = svgPart("g", {}, "coder-bits");
    bits.append(
      svgPart("path", { d: "M39.5 9 l-2.6 2.2 2.6 2.2 M44.5 9 l2.6 2.2 -2.6 2.2" }),
      svgPart("path", { d: "M5 13 l1.6 -4.4" }),
    );
    parts.push(bits);
  } else if (kind === "certifier") {
    // Hair in a bun, holding up a certificate with a ribbon seal.
    parts.push(svgPart("circle", { cx: "24", cy: "6.2", r: "4.2" }, "cartoon-hair certifier-bun"));
    const paper = svgPart("g", {}, "certifier-paper");
    paper.append(
      svgPart("rect", { x: "25", y: "35.5", width: "20", height: "14", rx: "1.2" }, "cert-sheet"),
      svgPart("path", { d: "M28 39.5 L40 39.5 M28 42.5 L37 42.5" }, "cert-sheet-lines"),
      svgPart("path", { d: "M39.6 47.4 L38.6 52 M42 47.4 L43 52" }, "cert-ribbon"),
      svgPart("circle", { cx: "40.8", cy: "46.4", r: "2.6" }, "cert-seal"),
      svgPart("circle", { cx: "26", cy: "44", r: "2.4" }, "cartoon-skin"),
      svgPart("circle", { cx: "44", cy: "44", r: "2.4" }, "cartoon-skin"),
    );
    parts.push(paper);
  } else if (kind === "tester") {
    // Lab coat, a clipboard of ticked checks and a magnifying glass.
    parts.push(
      svgPart("rect", { x: "7.5", y: "38.5", width: "11.5", height: "13.5", rx: "1.2" }, "tester-board"),
      svgPart("rect", { x: "11", y: "37.2", width: "4.5", height: "2.4", rx: ".6" }, "tester-clip"),
      svgPart("path", { d: "M9.4 43 l1.2 1.2 2.2 -2.4 M9.4 47.6 l1.2 1.2 2.2 -2.4" }, "tester-ticks"),
      svgPart("path", { d: "M14.2 43 L17.4 43 M14.2 47.6 L17.4 47.6" }, "tester-lines"),
    );
    const lens = svgPart("g", {}, "tester-lens");
    lens.append(
      svgPart("path", { d: "M36.5 50 C40 46.5 41 42 40.4 37.4" }, "gesture-arm"),
      svgPart("circle", { cx: "40.4", cy: "36.4", r: "2.5" }, "gesture-hand"),
      svgPart("path", { d: "M41.8 33.6 L44.6 30.4" }, "lens-handle"),
      svgPart("circle", { cx: "45.6", cy: "27.4", r: "4.4" }, "lens-glass"),
    );
    parts.push(lens);
  } else if (kind === "listener") {
    // Echo, the news reporter: a fedora with a PRESS card, a pencil behind his
    // ear, his reporter's notebook, and a hand-held microphone held out to the
    // visitor. A crossed-out microphone shows when the browser won't let him listen.
    parts.push(
      svgPart("path", { d: "M8.5 15.2 C14 12.6 34 12.6 39.5 15.2 C36 16.8 12 16.8 8.5 15.2 Z" }, "reporter-brim"),
      svgPart("path", { d: "M14.5 14 C14 7 17 4 24 4 C31 4 34 7 33.5 14 C28 12.8 20 12.8 14.5 14 Z" }, "reporter-crown"),
      svgPart("path", { d: "M14.6 12.4 C20 11.2 28 11.2 33.4 12.4 L33.5 14 C28 12.8 20 12.8 14.5 14 Z" }, "reporter-band"),
      svgPart("rect", { x: "16.2", y: "8.4", width: "7.6", height: "4", rx: ".5" }, "reporter-press"),
      svgPart("path", { d: "M17.4 10.4 L22.6 10.4" }, "reporter-press-text"),
      svgPart("path", { d: "M34.2 16.4 L39.4 21.8" }, "reporter-pencil"),
    );
    const notes = svgPart("g", {}, "listener-notes");
    notes.append(
      svgPart("rect", { x: "5.6", y: "38.4", width: "12.4", height: "13.6", rx: "1.2" }, "listener-pad"),
      svgPart("path", { d: "M5.6 39.6 L18 39.6" }, "listener-spiral"),
      svgPart("path", { d: "M8 43 L15.8 43 M8 46 L14.4 46 M8 49 L15.4 49" }, "listener-lines"),
      svgPart("path", { d: "M17.4 43.6 L22.6 37.4" }, "listener-pencil"),
      svgPart("circle", { cx: "16.6", cy: "44.4", r: "2.3" }, "cartoon-skin"),
    );
    // His press camera: raised to his face for a snapshot when he arrives.
    const camera = svgPart("g", {}, "reporter-camera");
    camera.append(
      svgPart("rect", { x: "15.5", y: "16.6", width: "17", height: "10.4", rx: "1.6" }, "camera-body"),
      svgPart("rect", { x: "17.4", y: "14.4", width: "4.6", height: "2.6", rx: ".5" }, "camera-flash-unit"),
      svgPart("circle", { cx: "24.8", cy: "21.8", r: "3.6" }, "camera-lens"),
      svgPart("circle", { cx: "24.8", cy: "21.8", r: "1.6" }, "camera-glass"),
      svgPart("circle", { cx: "14.4", cy: "24.6", r: "2.4" }, "cartoon-skin"),
      svgPart("circle", { cx: "33.6", cy: "24.6", r: "2.4" }, "cartoon-skin"),
      svgPart("path", { d: "M19.7 6 L19.7 1.6 M14.6 9.6 L11.4 6.6 M24.8 9.6 L28 6.6 M13 15.6 L8.6 15.6" }, "camera-flash-rays"),
      svgPart("circle", { cx: "19.7", cy: "15.6", r: "5.4" }, "camera-flash"),
    );
    const mic = svgPart("g", {}, "reporter-mic");
    mic.append(
      svgPart("path", { d: "M35.6 51 C39 47 40 41.5 39.2 37" }, "gesture-arm"),
      svgPart("path", { d: "M39.6 35.6 L43.4 30.2" }, "reporter-mic-handle"),
      svgPart("rect", { x: "40.4", y: "30.2", width: "4.4", height: "3.2", rx: ".5", transform: "rotate(-35 42.6 31.8)" }, "reporter-mic-flag"),
      svgPart("circle", { cx: "44.6", cy: "28", r: "2.8" }, "reporter-mic-head"),
      svgPart("circle", { cx: "39.2", cy: "36.4", r: "2.5" }, "gesture-hand"),
    );
    const waves = svgPart("g", {}, "listener-waves");
    waves.append(
      svgPart("path", { d: "M48.6 24.4 q1.8 3.6 0 7.2" }),
      svgPart("path", { d: "M51.2 22.2 q3 5.8 0 11.6" }),
    );
    const muted = svgPart("g", {}, "listener-muted");
    muted.append(
      svgPart("circle", { cx: "44", cy: "5", r: "6.2" }, "muted-badge"),
      svgPart("path", { d: "M44 1.4 a1.6 1.6 0 0 1 1.6 1.6 v2.6 a1.6 1.6 0 0 1 -3.2 0 v-2.6 a1.6 1.6 0 0 1 1.6 -1.6 Z M41.4 5.4 a2.6 2.6 0 0 0 5.2 0 M44 8 v1.4" }, "muted-mic"),
      svgPart("path", { d: "M39.8 0.8 L48.2 9.2" }, "muted-slash"),
    );
    parts.push(notes, mic, waves, muted, camera);
  } else if (kind === "zoomer") {
    // Max, the zoom-in agent: a backwards cap, and always his big magnifying
    // glass, with a magnified eye looking through it. The lens swells as he zooms.
    parts.push(
      svgPart("path", { d: "M13 15.5 C13 7 35 7 35 15.5 Z" }, "zoomer-cap"),
      svgPart("path", { d: "M10 15 L15 13.6 L15.4 16 L10.6 17 Z" }, "zoomer-peak"),
    );
    const glass = svgPart("g", {}, "zoomer-glass");
    glass.append(
      svgPart("path", { d: "M35.4 51 C38.4 47.4 39 43 38 39.4" }, "gesture-arm"),
      svgPart("path", { d: "M38.6 37.6 L41.4 33.6" }, "zoomer-handle"),
      svgPart("circle", { cx: "44.4", cy: "28.6", r: "6.2" }, "zoomer-lens"),
      svgPart("circle", { cx: "44.4", cy: "28.6", r: "2.4" }, "zoomer-eye"),
      svgPart("circle", { cx: "45.2", cy: "27.8", r: ".8" }, "zoomer-glint"),
      svgPart("path", { d: "M40.6 25.4 a5 5 0 0 1 3 -2" }, "zoomer-shine"),
      svgPart("circle", { cx: "38.2", cy: "38.8", r: "2.5" }, "gesture-hand"),
    );
    const sparkles = svgPart("g", {}, "zoom-sparkles");
    sparkles.append(svgPart("path", { d: "M50 18 l1.4 3 3 1.4 -3 1.4 -1.4 3 -1.4 -3 -3 -1.4 3 -1.4 Z M36 17 l.8 1.6 1.6 .8 -1.6 .8 -.8 1.6 -.8 -1.6 -1.6 -.8 1.6 -.8 Z" }));
    parts.push(glass, sparkles);
  } else if (kind === "shrinker") {
    // Mini, the zoom-out agent: a ponytail, goggles up on her forehead, and her
    // shrink light, whose beam shows when she fires it.
    parts.push(
      svgPart("path", { d: "M33.6 12 C40 11 42 17 40.6 25 C39.6 21 38 17.6 34.6 16.4 Z" }, "cartoon-hair shrinker-tail"),
      svgPart("rect", { x: "15.6", y: "11.8", width: "16.8", height: "4.4", rx: "2.2" }, "shrinker-strap"),
      svgPart("circle", { cx: "20.4", cy: "14", r: "2.6" }, "shrinker-goggle"),
      svgPart("circle", { cx: "27.6", cy: "14", r: "2.6" }, "shrinker-goggle"),
    );
    const ray = svgPart("g", {}, "shrinker-ray");
    ray.append(
      svgPart("path", { d: "M35.4 51 C38.4 47.4 39.4 43 38.4 39" }, "gesture-arm"),
      svgPart("rect", { x: "36.4", y: "34", width: "9", height: "4.6", rx: "1.6" }, "ray-body"),
      svgPart("path", { d: "M39 38.4 L38.4 42" }, "ray-grip"),
      svgPart("path", { d: "M45.4 33 L48.6 31.4 L48.6 41.2 L45.4 39.6 Z" }, "ray-dish"),
      svgPart("circle", { cx: "40.8", cy: "36.3", r: ".9" }, "ray-light"),
      svgPart("circle", { cx: "38.6", cy: "39.2", r: "2.4" }, "gesture-hand"),
    );
    const beam = svgPart("path", { d: "M48.6 33 L60 28 L60 44.6 L48.6 39.6 Z" }, "shrinker-beam");
    parts.push(ray, beam);
  } else if (kind === "stylist") {
    // Stella, the font stylist: a beret, a paintbrush, and a type card whose
    // "Aa" is drawn in the site's current font, so it changes with every style.
    parts.push(
      svgPart("path", { d: "M12.4 15 C11 8 20 5.2 27 5.6 C34 6 38.4 9.6 36 14.6 C30 12.4 19 12.4 12.4 15 Z" }, "stylist-beret"),
      svgPart("path", { d: "M25 5.8 L25.6 3" }, "stylist-stalk"),
    );
    const card = svgPart("g", {}, "stylist-card");
    const glyph = svgPart("text", { x: "12", y: "48.6", "text-anchor": "middle" }, "stylist-glyph");
    glyph.textContent = "Aa";
    card.append(
      svgPart("rect", { x: "3.6", y: "38.6", width: "16.8", height: "13", rx: "1.6" }, "stylist-sheet"),
      glyph,
      svgPart("circle", { cx: "19.4", cy: "44.6", r: "2.3" }, "cartoon-skin"),
    );
    const brush = svgPart("g", {}, "stylist-brush");
    brush.append(
      svgPart("path", { d: "M35.4 51 C38.4 47.4 39.2 43 38.2 39.2" }, "gesture-arm"),
      svgPart("path", { d: "M39 37.6 L44.8 29.4" }, "brush-handle"),
      svgPart("path", { d: "M44.4 30 L46.6 26.2 C47.6 24.6 49.2 25.6 48.4 27.2 L46 31.2 Z" }, "brush-tip"),
      svgPart("circle", { cx: "38.2", cy: "38.8", r: "2.4" }, "gesture-hand"),
    );
    const swirl = svgPart("path", { d: "M47.6 21 q4 -3 6.4 1 q1.6 3.4 -2.4 4.4" }, "stylist-swirl");
    parts.push(card, brush, swirl);
  } else if (kind === "counter") {
    // Tilly, the visitor counter: an usher's pillbox cap, a lanyard badge, and a
    // hand tally clicker she presses for every new visitor.
    parts.push(
      svgPart("path", { d: "M15 13.6 C15 8.4 33 8.4 33 13.6 L33 15.6 L15 15.6 Z" }, "counter-cap"),
      svgPart("path", { d: "M15 15 L33 15" }, "counter-cap-band"),
      svgPart("path", { d: "M20 37.5 L24 46 L28 37.5" }, "counter-lanyard"),
      svgPart("rect", { x: "21.4", y: "45", width: "5.2", height: "6", rx: "1" }, "counter-badge"),
    );
    const clicker = svgPart("g", {}, "counter-clicker");
    const digits = svgPart("text", { x: "43", y: "37.4", "text-anchor": "middle" }, "counter-digits");
    digits.textContent = "0042";
    clicker.append(
      svgPart("path", { d: "M34.6 51 C37.4 47.6 38.6 44 38.2 40.6" }, "gesture-arm"),
      svgPart("circle", { cx: "43", cy: "37", r: "6.6" }, "counter-body"),
      svgPart("rect", { x: "38.6", y: "34.6", width: "8.8", height: "4.2", rx: ".8" }, "counter-window"),
      digits,
      svgPart("rect", { x: "41.4", y: "27.4", width: "3.2", height: "3.4", rx: ".8" }, "counter-button"),
      svgPart("circle", { cx: "38.4", cy: "41.6", r: "2.4" }, "gesture-hand"),
    );
    const plus = svgPart("text", { x: "51", y: "26" }, "counter-plus");
    plus.textContent = "+1";
    parts.push(clicker, plus);
  } else if (kind === "feedback") {
    // Fern, the feedback agent: a green beret, and a clipboard with a thumbs up
    // and a thumbs down that she ticks for every rated answer.
    parts.push(
      svgPart("path", { d: "M14.6 15 C13.4 9 31 6.4 33.8 12.6 C34.6 14.6 33 15.6 31 15.4 L16 15.6 Z" }, "feedback-beret"),
      svgPart("circle", { cx: "24", cy: "8.6", r: "1.3" }, "feedback-beret-tip"),
    );
    const board = svgPart("g", {}, "feedback-board");
    const up = svgPart("text", { x: "43", y: "34.6", "text-anchor": "middle" }, "feedback-up");
    up.textContent = "▲";
    const down = svgPart("text", { x: "43", y: "42.8", "text-anchor": "middle" }, "feedback-down");
    down.textContent = "▼";
    board.append(
      svgPart("path", { d: "M33.6 51 C36 48 37.4 44.6 37.4 41.4" }, "gesture-arm"),
      svgPart("rect", { x: "37", y: "27", width: "12", height: "18", rx: "1.4" }, "feedback-clipboard"),
      svgPart("rect", { x: "40.6", y: "25.6", width: "4.8", height: "2.8", rx: ".8" }, "feedback-clip"),
      up,
      down,
      svgPart("circle", { cx: "37.6", cy: "42", r: "2.4" }, "gesture-hand"),
    );
    const pencil = svgPart("path", { d: "M51.6 22 L54.2 24.6 L47.6 31.2 L45 31.4 L45.2 28.8 Z" }, "feedback-pencil");
    parts.push(board, pencil);
  } else {
    // A raised hand: the visitor is asking.
    parts.push(svgPart("path", { d: "M40 52 L40 40 C40 37 41.5 34 43.5 34 C45.5 34 46.5 36 46 39 L44.5 52 Z" }, "cartoon-skin cartoon-hand"));
  }
  svg.append(...parts);
  figure.append(svg);
  return figure;
}

// Arms and hands, one pose per mood; CSS shows the one that matches.
function gesture(name, arms, hands, extras = []) {
  const group = svgPart("g", {}, `gesture gesture-${name}`);
  arms.forEach((d) => group.append(svgPart("path", { d }, "gesture-arm")));
  hands.forEach(([cx, cy, r = 2.8]) => group.append(svgPart("circle", { cx, cy, r }, "gesture-hand")));
  extras.forEach((d) => group.append(svgPart("path", { d }, "gesture-finger")));
  return group;
}

function agentGestures() {
  return [
    // Thinking: hand on the chin, tapping.
    gesture("chin", ["M34 52 C34 45 31 39 27.5 35.5"], [[26.5, 34]], ["M25 32.4 L23.6 31"]),
    // Thinking, reading: an open book, a page turning.
    (() => {
      const group = gesture("book", ["M9 52 C9 48 11 46.5 14 46.5", "M39 52 C39 48 37 46.5 34 46.5"], [[14, 46.5], [34, 46.5]]);
      group.prepend(
        svgPart("path", { d: "M13.5 39.5 L24 41.5 L34.5 39.5 L34.5 48.5 L24 50.5 L13.5 48.5 Z" }, "book-cover"),
        svgPart("path", { d: "M14.5 39.8 L24 41.8 L24 49.8 L14.5 47.8 Z" }, "book-page"),
        svgPart("path", { d: "M24 41.8 L33.5 39.8 L33.5 47.8 L24 49.8 Z" }, "book-page"),
        svgPart("path", { d: "M16.5 42.4 L22 43.5 M16.5 44.4 L22 45.5 M26 43.5 L31.5 42.4 M26 45.5 L31.5 44.4" }, "book-lines"),
      );
      group.append(svgPart("path", { d: "M24 41.8 L33.5 39.8 L33.5 47.8 L24 49.8 Z" }, "book-flip"));
      return group;
    })(),
    // Thinking, Sherlock: deerstalker and magnifying glass.
    (() => {
      const group = svgPart("g", {}, "gesture gesture-sherlock");
      group.append(
        svgPart("path", { d: "M12.4 17.5 C11.5 6.5 36.5 6.5 35.6 17.5 Z" }, "hat-crown"),
        svgPart("path", { d: "M17.5 9.8 L16.6 17 M24 7.9 L24 17 M30.5 9.8 L31.4 17 M13 13.5 L35 13.5" }, "hat-check"),
        svgPart("ellipse", { cx: "24", cy: "17.4", rx: "14.5", ry: "2.1" }, "hat-brim"),
        svgPart("path", { d: "M22.6 7.6 L25.4 7.6" }, "hat-bow"),
      );
      const lens = svgPart("g", {}, "sherlock-lens");
      lens.append(
        svgPart("path", { d: "M37 47 C40 45 41 43.5 41.5 41.5" }, "gesture-arm"),
        svgPart("path", { d: "M40.4 41.4 L42.6 37.6" }, "lens-handle"),
        svgPart("circle", { cx: "41.2", cy: "41.6", r: "2.6" }, "gesture-hand"),
        svgPart("circle", { cx: "44.2", cy: "33", r: "4.6" }, "lens-glass"),
      );
      group.append(lens);
      return group;
    })(),
    // Aha: one finger up.
    gesture("idea", ["M37 47 C40.5 45 42 42 42.5 38.5"], [[42.6, 36.6, 2.8]], ["M42.8 34 L43 30.2"]),
    // Talking: an open hand, explaining.
    gesture("talk", ["M37 47 C41 45 43 42 44 38"], [[44.6, 35.8, 3]], ["M44.6 32.8 L44.9 30.6", "M46.6 33.6 L47.8 31.8", "M42.6 33.6 L41.8 31.8"]),
    // Happy: thumbs up.
    gesture("thumb", ["M37 47 C41 45.5 43 43 43.5 40"], [[43.6, 38.4, 3]], ["M43.4 35.6 L43.4 32.4"]),
    // Angry: a raised, shaking fist.
    gesture("fist", ["M37 46 C41 41 42.5 36 42.5 31.5"], [[42.6, 29, 3.3]], ["M40.6 28 L44.6 28", "M40.6 30 L44.6 30"]),
    // Sorry: a shrug, palms up.
    gesture("shrug", ["M11 47 C6.5 46 4.5 43 4 40", "M37 47 C41.5 46 43.5 43 44 40"], [[3.8, 38.2], [44.2, 38.2]]),
  ];
}

// Each question gets a random way of thinking.
const THINK_STYLES = ["chin", "book", "walk", "sherlock"];

// Randomness here is cosmetic (animations, names, sound), but it all comes from
// the browser's CSPRNG anyway, so nothing on the page uses Math.random.
function randomIndex(length) {
  const value = new Uint32Array(1);
  crypto.getRandomValues(value);
  return value[0] % length;
}

function startThinking(message) {
  if (!message.dataset.think) {
    const pick = THINK_STYLES[randomIndex(THINK_STYLES.length)];
    message.dataset.think = pick;
    message.classList.add(`think-${pick}`);
    playSfx(pick);
  } else {
    playSfx("step");
  }
  setMood(message, "thinking");
  message.classList.add("is-pondering");
}

// The message queue, made visible: a postman walks in with the question as a
// letter, hands it to the agent and leaves; the agent reads it, then thinks.
function postmanDelivers(message) {
  if (!message || message.dataset.posted) return; // one delivery per question
  message.dataset.posted = "1";
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const delivery = document.createElement("span");
  delivery.className = "postman-delivery";
  delivery.setAttribute("aria-hidden", "true");
  delivery.append(cartoonFigure("postman"));
  message.append(delivery);
  // He picks the letter up from the visitor (the figure beside their question)
  // and walks it over to the agent.
  const asker = message.previousElementSibling?.classList.contains("user-message")
    ? message.previousElementSibling.querySelector(".cartoon")
    : null;
  if (asker) {
    const from = asker.getBoundingClientRect();
    const to = message.getBoundingClientRect();
    delivery.style.setProperty("--from-x", `${Math.round(from.left - to.left)}px`);
    delivery.style.setProperty("--from-up", `${Math.round(to.bottom - from.bottom + 2)}px`);
  }
  playSfx("step");
  const handOver = reduced ? 0 : 750; // a quick postman
  setTimeout(() => {
    delivery.classList.add("is-handing-over");
    message.classList.add("is-reading-letter"); // the agent opens the letter
  }, handOver);
  setTimeout(() => delivery.classList.add("is-leaving"), handOver + 300);
  setTimeout(() => {
    delivery.remove();
    message.classList.remove("is-reading-letter");
  }, handOver + (reduced ? 700 : 850));
}

const STEP_BEAT_MS = 900;
const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

// Fade the bubble's text out, change it, and fade it back in.
function swapText(content, change) {
  content.classList.add("is-swapping");
  return wait(180).then(() => {
    change();
    content.classList.remove("is-swapping");
    chatMessages.scrollTop = chatMessages.scrollHeight;
  });
}

// Splitting a message into its questions is detective work: Sherlock pose.
function becomeSherlock(message) {
  if (message.dataset.think === "sherlock") return;
  if (message.dataset.think) message.classList.remove(`think-${message.dataset.think}`);
  message.dataset.think = "sherlock";
  message.classList.add("think-sherlock");
  playSfx("sherlock");
}

const MOODS = ["happy", "thinking", "idea", "talking", "shocked", "angry", "sorry", "asking", "fever"];
const MOOD_SOUNDS = { idea: "idea", shocked: "gasp", angry: "grumble", sorry: "sorry", fever: "sorry" };

function setMood(message, mood) {
  if (!message) return;
  if (MOOD_SOUNDS[mood] && !message.classList.contains(`mood-${mood}`)) playSfx(MOOD_SOUNDS[mood]);
  MOODS.forEach((name) => message.classList.toggle(`mood-${name}`, name === mood));
}

// Words speech engines mispronounce ("AI" read as "eye"): spelled the way they're said.
const SAY_AS = {
  // Speech engines turn "A.I." back into "AI" and say "eye": spell it by sound.
  AI: "ay eye",
  AIs: "ay eyes",
  GenAI: "Gen ay eye",
  OpenAI: "Open ay eye",
  "Agentic AI": "Agentic ay eye",
  A2A: "ay to ay",
  a2a: "ay to ay",
  "CI/CD": "C.I. C.D.",
  // Said as words: "R back", "ay back".
  "RBAC/ABAC": "R back and ay back",
  "ABAC/RBAC": "ay back and R back",
  RBAC: "R back",
  ABAC: "ay back",
  // The noun "résumé", not the verb "resume" ("ri-zoom").
  resume: "rezumay",
  Resume: "Rezumay",
  resumes: "rezumays",
  Resumes: "Rezumays",
  "résumé": "rezumay",
  "Résumé": "Rezumay",
  LLM: "L.L.M.",
  llm: "L.L.M.",
  llms: "L.L.M.s",
  LLMs: "L.L.M.s",
  LLMOps: "L.L.M. Ops",
  MLOps: "M.L. Ops",
  ML: "M.L.",
  NLP: "N.L.P.",
  OCR: "O.C.R.",
  MCP: "M.C.P.",
  mcp: "M.C.P.",
  Mcp: "M.C.P.",
  MCPs: "M.C.P.s",
  "MCP server": "M.C.P. server",
  "MCP servers": "M.C.P. servers",
  GCP: "G.C.P.",
  gcp: "G.C.P.",
  AWS: "A.W.S.",
  aws: "A.W.S.",
  SDLC: "S.D.L.C.",
  sdlc: "S.D.L.C.",
  SKU: "S.K.U.",
  SKUs: "S.K.U.s",
  RFP: "R.F.P.",
  RFQ: "R.F.Q.",
  "RFP/RFQ": "R.F.P. and R.F.Q.",
  "RFQ/RFP": "R.F.Q. and R.F.P.",
  "RFP/RFQs": "R.F.P.s and R.F.Q.s",
  RFPs: "R.F.P.s",
  RFQs: "R.F.Q.s",
  "Agentic RFP/RFQ": "Agentic R.F.P. and R.F.Q.",
  FDE: "F.D.E.",
  UI: "U.I.",
  UX: "U.X.",
  "UI/UX": "U.I. and U.X.",
  CV: "C.V.",
  IST: "I.S.T.",
  CTC: "C.T.C.",
  SaaS: "sass",
  GraphRAG: "Graph rag",
  RAG: "rag",
  "Neo4j": "Neo four jay", // not "4 J" (read as "4 joules")
  serverless: "server less",
  Serverless: "Server less",
  Accenture: "Ak-sen-chur", // not "accen-tour"
  PyMuPDF: "Py Mu P.D.F.",
  Detectron2: "Detectron 2",
  k8s: "Kubernetes",
  AKS: "A.K.S.",
  aks: "A.K.S.",
  EKS: "E.K.S.",
  GKE: "G.K.E.",
  ECS: "E.C.S.",
  // Terms from the resume itself.
  ACS: "A.C.S.",
  AISSCE: "A.I.S.S.C.E.",
  "AZ-900": "A.Z. 900",
  DB: "D.B.",
  AlloyDB: "Alloy D.B.",
  CosmosDB: "Cosmos D.B.",
  GPT: "G.P.T.",
  PDF: "P.D.F.",
  PDFs: "P.D.F.s",
  QA: "Q.A.",
  XER: "X.E.R.",
  "NICE-DT": "nice D.T.",
  P6: "pee 6",
  CLIP: "clip",
  DINO: "dino",
  YOLO: "yolo",
  YOLOv8: "yolo v 8",
  ONNX: "on nicks",
  onnx: "on nicks",
  WebApp: "Web App",
  WebApps: "Web Apps",
  WebJobs: "Web Jobs",
  K8s: "Kubernetes",
  // Education boards and grades.
  CBSE: "C.B.S.E.",
  ICSE: "I.C.S.E.",
  ISC: "I.S.C.",
  HS: "H.S.",
  WBBSE: "W.B.B.S.E.",
  WBCHSE: "W.B.C.H.S.E.",
  CGPA: "C.G.P.A.",
  SGPA: "S.G.P.A.",
  GPA: "G.P.A.",
  VIT: "V.I.T.",
  PoC: "P.O.C.",
  "Sr.": "Senior",
  "Jr.": "Junior",
  "M.Tech": "M Tech",
  "B.Tech": "B Tech",
  "e.g.": "for example",
  "i.e.": "that is",
  "vs.": "versus",
};
// Dotted letters ("R.B.A.C.", "L.L.M.s") become letter names ("ar bee ay see"):
// engines read a lone "A." as "uh" and "A.I." as "eye".
const LETTER_NAMES = {
  A: "ay", B: "bee", C: "see", D: "dee", E: "ee", F: "eff", G: "jee", H: "aitch",
  I: "eye", J: "jay", K: "kay", L: "el", M: "em", N: "en", O: "oh", P: "pee",
  Q: "cue", R: "ar", S: "es", T: "tee", U: "you", V: "vee", W: "double you",
  X: "ex", Y: "why", Z: "zed",
};
// Phone voices (Android / Google) say spaced capitals as letters but stumble on
// the spelled-out forms ("ay eye"), so they get "A I", "L L M", "P D F".
const PHONE_SAY_AS = {
  AI: "A I", AIs: "A Is", GenAI: "Gen A I", OpenAI: "Open A I", "Agentic AI": "Agentic A I",
  A2A: "A to A", a2a: "A to A",
};
Object.keys(SAY_AS).forEach((word) => {
  if (word in PHONE_SAY_AS) return;
  PHONE_SAY_AS[word] = SAY_AS[word].replace(
    /((?:[A-Z]\.){2,})(s?)/g,
    (_match, letters, plural) => letters.split(".").filter(Boolean).join(" ") + (plural ? "s" : ""),
  );
});
Object.keys(SAY_AS).forEach((word) => {
  SAY_AS[word] = SAY_AS[word].replace(
    /((?:[A-Z]\.){2,})(s?)/g,
    (_match, letters, plural) =>
      letters.split(".").filter(Boolean).map((letter) => LETTER_NAMES[letter]).join(" ") +
      (plural ? "s" : ""),
  );
});
// Natural (neural) device voices, such as Edge "Online (Natural)" and Apple
// "Premium/Enhanced", say acronyms and company names correctly by themselves;
// the spelled-out forms above make them sound worse. They only need these.
const NATURAL_SAY_AS = {
  resume: "résumé", Resume: "Résumé", resumes: "résumés", Resumes: "Résumés",
  "Neo4j": "Neo four J", serverless: "server less", Serverless: "Server less",
  "RBAC/ABAC": "R back and ay back", "ABAC/RBAC": "ay back and R back",
  RBAC: "R back", ABAC: "ay back", ONNX: "on nicks", onnx: "on nicks",
  "RFP/RFQ": "R F P and R F Q", "RFQ/RFP": "R F Q and R F P",
  "RFP/RFQs": "R F Ps and R F Qs", "Agentic RFP/RFQ": "Agentic R F P and R F Q",
  RFP: "R F P", RFQ: "R F Q", RFPs: "R F Ps", RFQs: "R F Qs",
  "CI/CD": "C I C D", "UI/UX": "U I and U X", GraphRAG: "Graph RAG",
  "Sr.": "Senior", "Jr.": "Junior", "M.Tech": "M Tech", "B.Tech": "B Tech",
  "e.g.": "for example", "i.e.": "that is", "vs.": "versus",
  k8s: "Kubernetes", K8s: "Kubernetes", SaaS: "sass", "AZ-900": "A Z 900",
  P6: "P 6", YOLOv8: "YOLO v8", PyMuPDF: "Py Mu PDF", "NICE-DT": "nice D T",
};
// No lookbehind anywhere in this file: Safari before iOS 16.4 can't parse it, and
// one unparsable regex stops the whole script. The leading character is captured
// instead and put back.
const SAY_AS_PATTERN = new RegExp(
  `(^|[^\\w.])(${[...new Set([...Object.keys(SAY_AS), ...Object.keys(NATURAL_SAY_AS)])]
    .sort((x, y) => y.length - x.length)
    .map((word) => word.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&"))
    .join("|")})(?![\\w])`,
  "g",
);

// Flat character classes, no nested repetition (no catastrophic backtracking):
// a domain is a name, a dot, then names and dots ending in a letter or digit.
const SPEECH_EMAIL = /\b([\w.+-]+)@([\w-]+\.[\w.-]*[\w-])\b/g;
const SPEECH_URL = /\b(?:https?:\/\/|www\.)[^\s<>()\]]+|\b[\w-][\w.-]*\.(?:com|in|org|net|io|dev|ai|co)(?:\/[^\s),]*)?(?=[\s),.;:!?]|$)/gi;
// 10 to 15 digits, optionally with a "+" country code and spaces or dashes. The
// leading character is captured and put back (no lookbehind: old Safari).
const SPEECH_PHONE = /(^|[\s(:])(\+?\d(?:[ -]?\d){9,14})(?!\d)/g;
const SPOKEN_SITES = [[/linkedin\./i, "LinkedIn"], [/github\./i, "GitHub"]];

function spokenSite(url) {
  const known = SPOKEN_SITES.find(([pattern]) => pattern.test(url));
  return known ? known[1] : "";
}

// What the voice reads: the answer without Markdown symbols or citation markers,
// so "**Sr. AI Engineer** [S1]" is read as "Sr. AI Engineer".
// voice: "browser" (older desktop voices), "phone" (Android) or "natural".
function speechText(text, voice = "browser") {
  const sayAs = { browser: SAY_AS, phone: PHONE_SAY_AS, natural: NATURAL_SAY_AS }[voice] || SAY_AS;
  return String(text || "")
    .replace(/```[\s\S]*?```/g, " ")                      // code blocks
    .replace(/\[([^\]]+)\]\((?:[^)(]|\([^)]*\))*\)/g, "$1") // links -> link text
    // Emails: "name at gmail dot com", not read symbol by symbol.
    .replace(SPEECH_EMAIL, (_match, user, domain) =>
      `${user.replace(/\./g, " dot ").replace(/_/g, " underscore ").replace(/-/g, " dash ")} at ${domain.split(".").join(" dot ")}`)
    // Web addresses are never read out (no "a link", no letters and slashes):
    // a known site is named ("LinkedIn"), anything else is left out.
    .replace(SPEECH_URL, (url) => spokenSite(url))
    .replace(/\b(LinkedIn|GitHub)\b\W{0,6}\1\b/gi, "$1")   // "**LinkedIn:** LinkedIn"
    .replace(/\(\s*\)|\[\s*\]/g, "")                        // emptied brackets
    // Phone numbers digit by digit, with a pause between groups, not as one
    // huge number ("ninety-eight thousand ...").
    .replace(SPEECH_PHONE, (_match, lead, number) => {
      const plus = number.startsWith("+") ? "plus " : "";
      return lead + plus + number.replace(/^\+/, "").split(/[ -]+/)
        .map((group) => group.split("").join(" ")).join(", ");
    })
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")             // images -> alt text
    .replace(/\[([^\]]+)\]\((?:[^)(]|\([^)]*\))*\)/g, "$1") // links -> link text
    // Citations: [S1], [P2], [S1, S2, S4], [S1-S3], [S1; P2], "[S1] [S2]".
    .replace(/\s*\[\s*[SP]\d[\d\s,;\-–SP]*\]/g, "")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")                   // headings
    .replace(/^\s{0,3}>\s?/gm, "")                        // block quotes
    .replace(/^\s*(?:[-*+•]|\d+[.)])\s+/gm, "")           // list markers
    .replace(/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/gm, " ")     // horizontal rules
    .replace(/(\*\*|__)(.+?)\1/g, "$2")                   // bold
    .replace(/(^|[\s(])[*_]([^*_\n]+)[*_](?=[\s).,!?:;]|$)/g, "$1$2") // italics
    .replace(/~~(.+?)~~/g, "$1")                          // strikethrough
    .replace(/`([^`]+)`/g, "$1")                          // inline code
    .replace(/\b([Ss])h{2,}\b/g, "$1hush")                // "Shh" is spelled out by voices; "shush" isn't
    .replace(SAY_AS_PATTERN, (_match, lead, word) => lead + (sayAs[word] ?? word))
    .replace(/\b[A-Z]{6,}\b/g, (word) => word.toLowerCase()) // headings: "EXPERIENCE"
    .replace(/[*_`#|]+/g, " ")                            // any stray symbols
    .replace(/\s*(?:-+>|=+>|→|⟶|⇒|➜|➔|➝|➞|⮕|»)\s*/g, " to ")   // arrows read as "to"
    .replace(/\s*(?:<-|<=|←|⇐|⟵|«)\s*/g, " from ")
    .replace(/\s*[↑↓↔⇄⇅]\s*/g, " ")
    .replace(/\s+&\s+/g, " and ")
    // "Jul 2021 – Feb 2024", "2021-2024", "Oct 2026 – Present": ranges read "to".
    .replace(/(\d)\s*[–—]\s*(?=\w)/g, "$1 to ")
    .replace(/(\b\d{4})-(\d{4}\b)/g, "$1 to $2")
    .replace(/(\d)\+(?=\s|$|[.,;)])/g, "$1 plus")         // 5+ years
    .replace(/~\s*(?=\d)/g, "about ")                      // ~3 -> about 3
    .replace(/(\d)\s*%/g, "$1 percent")
    .replace(/([A-Za-z])\/(?=[A-Za-z])/g, "$1 or ")     // RFP/RFQ -> RFP or RFQ
    // Citation links show as "↗": never read arrows, shapes, check marks or bullets.
    .replace(/[\u2190-\u21FF\u27F0-\u27FF\u2900-\u297F\u2B00-\u2BFF\u{1F800}-\u{1F8FF}\u2700-\u27BF\u25A0-\u25FF\u2600-\u26FF\u2022\u00B7]/gu, " ")
    .replace(/\p{Extended_Pictographic}\uFE0F?/gu, " ")  // emoji
    .replace(/\s+([.,!?;:])/g, "$1")
    .replace(/[ \t]+/g, " ")
    .replace(/(^|[^.])\.\.(?!\.)/g, "$1.") // "A.I.." at a sentence end
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    // Headings and list items have no full stop; add one so the voice pauses.
    .map((line) => (/[.!?:;]$/.test(line) ? line : `${line}.`))
    .join("\n");
}

// The text the Listen button reads: the answer's Markdown (it keeps the line
// breaks, so every paragraph, heading and bullet gets its own pause), or else
// the shown blocks one per line. `textContent` alone runs bullets and
// paragraphs together with no pauses, which sounds robotic.
function spokenText(content) {
  if (!content) return "";
  const message = content.closest(".chat-message");
  const saved = message ? transcriptData.get(message) : null;
  if (saved && saved.text) return saved.text;
  const blocks = [...content.querySelectorAll("p, li, h3, h4, h5, h6")];
  return blocks.length ? blocks.map((block) => block.textContent).join("\n") : content.textContent || "";
}

// Bumped by every stop, so speech still waiting for the voice list (below) is
// dropped instead of starting after the visitor has stopped it.
let speechGeneration = 0;

function stopSpeech() {
  speechGeneration += 1;
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

// Phones load their voices after the page: until "voiceschanged" fires,
// getVoices() is empty and the phone's plain default voice would read the
// answer. Wait for the list briefly (never past the tap's user activation),
// then run `callback`; if speech was stopped in the meantime, run `dropped`
// instead, as a cancelled utterance would (so buttons reset).
function withVoices(callback, dropped) {
  const generation = speechGeneration;
  const synth = window.speechSynthesis;
  if (synth.getVoices().length || !synth.addEventListener) {
    callback();
    return;
  }
  let started = false;
  const start = () => {
    if (started) return;
    started = true;
    synth.removeEventListener("voiceschanged", start);
    if (generation === speechGeneration) callback();
    else if (dropped) dropped();
  };
  synth.addEventListener("voiceschanged", start);
  setTimeout(start, 800);
}

// How far a pitch is bent before it sounds robotic. Phone voices (Android's and
// iOS's built-in ones) distort quickly, so they get a narrower range; the
// persona or character then comes from the voice and its rate, not a big shift.
const PITCH_RANGE = { phone: [0.88, 1.12], other: [0.7, 1.3] };

function isPhone() {
  return /Android|iPhone|iPad|iPod/i.test(navigator.userAgent)
    || (/Macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1); // iPadOS
}

function naturalPitch(pitch) {
  const [low, high] = PITCH_RANGE[isPhone() ? "phone" : "other"];
  return Math.min(high, Math.max(low, pitch));
}

function speak(text, button, onDone) {
  if (!("speechSynthesis" in window)) return;
  const wasPlaying = activeSpeechButton === button;
  stopSpeech();
  if (activeSpeechButton) activeSpeechButton.textContent = "▶ Listen";
  activeSpeechButton = undefined;
  if (wasPlaying) return;
  activeSpeechButton = button;
  button.textContent = "■ Stop";
  browserSpeak(text, () => {
    if (activeSpeechButton === button) {
      button.textContent = "▶ Listen";
      activeSpeechButton = undefined;
    }
    if (onDone) onDone();
  });
}

function browserSpeak(text, finish) {
  if (!("speechSynthesis" in window)) {
    finish();
    return;
  }
  withVoices(() => {
    const voice = personaVoice();
    const utterance = new SpeechSynthesisUtterance(speechText(text, voiceStyle(voice)));
    if (voice) utterance.voice = voice;
    // No voice of the right kind on this device (common on phones, which often
    // have only a female voice): a gentle shift toward the persona. A big one
    // (it used to be 0.62 for a male persona) made phone voices sound robotic.
    const matched = voice && voiceKind(voice) === persona.value;
    if (persona.value === "female") utterance.pitch = naturalPitch(matched ? 1.08 : 1.12);
    else utterance.pitch = naturalPitch(matched ? 0.96 : 0.88);
    utterance.lang = voice?.lang || "en-IN";
    utterance.rate = 0.96;
    utterance.onend = finish;
    utterance.onerror = finish;
    window.speechSynthesis.speak(utterance);
  }, finish);
}

document.querySelectorAll(".speech-button").forEach((button) => {
  const content = button.closest(".chat-message").querySelector(".message-content, p");
  button.addEventListener("click", () => speak(spokenText(content), button));
  button.after(copyButton(button.closest(".chat-message").querySelector(".message-content, p")));
});

// ---- Download the chat as a PDF (header with Priyojit's details, page footer) -------
const chatExportButton = document.querySelector("#chat-export");

function chatTranscript() {
  return [...chatMessages.querySelectorAll(".chat-message.user-message, .chat-message.assistant-message")]
    .filter((message) => !message.classList.contains("is-error") && !message.classList.contains("listener-message"))
    .map((message) => {
      const role = message.classList.contains("user-message") ? "user" : "assistant";
      const saved = transcriptData.get(message);
      const content = message.querySelector(".message-content, p");
      const text = (saved ? saved.text : content ? content.textContent : "").trim().slice(0, 6000);
      // No sources: the PDF leaves citations out (their links expire) and
      // points to the resume instead.
      return { role, text };
    })
    .filter((message) => message.text)
    .slice(-80);
}

document.querySelector("#chat-save-pdf").addEventListener("click", () => chatExportButton.click());

chatExportButton.addEventListener("click", () => {
  const messages = chatTranscript();
  if (!messages.length) return;
  chatExportButton.disabled = true;
  chatExportButton.classList.add("is-busy");
  fetch("/api/chat/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      messages,
      // The reader's zone (e.g. Asia/Kolkata), so the PDF shows their local time and IST etc.
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
    }),
  })
    .then((response) => {
      if (!response.ok) throw new Error("Could not create the PDF.");
      return response.blob();
    })
    .then((blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      const now = new Date();
      const pad = (value) => String(value).padStart(2, "0");
      const stamp = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}_${pad(now.getHours())}-${pad(now.getMinutes())}`;
      link.download = `Priyojit-Chakraborty-chat-${stamp}.pdf`; // local date and time
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 10000);
      playSfx("done");
    })
    .catch(() => playSfx("sorry"))
    .finally(() => {
      chatExportButton.disabled = false;
      chatExportButton.classList.remove("is-busy");
    });
});

const chatOffline = document.querySelector("#chat-offline");

// Shut the chatbot down for everyone once today's site-wide LLM budget is used:
// the agent says its work is over and it's too tired, asks to talk tomorrow after
// the refill time, pulls its bed in, tucks in and falls asleep next to an alarm
// clock set to that time. Then Bruno the bouncer walks in: "Sorry, they're tired."
let bedtimeShown = false;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function wakeTimes() {
  const ist = (chatState.resetLabel || "").replace(/, .*$/, "") || "5:30 AM IST";
  const local = chatState.resetIso && !visitorIsInIndia ? formatLocalReset(chatState.resetIso) : "";
  const clock = /^(\d{1,2}:\d{2})\s*(AM|PM)/i.exec(ist);
  return { ist, local, clockTime: clock ? clock[1] : "5:30", clockPeriod: clock ? `${clock[2]} IST` : "IST" };
}

function buildBedtimeScene() {
  const { ist, local, clockTime, clockPeriod } = wakeTimes();
  const scene = el("div", "chat-message bedtime is-signoff");
  scene.setAttribute("role", "status");
  const banner = el(
    "p",
    "bedtime-banner",
    `My work is over and I'm too tired. Can we talk tomorrow, after ${ist}` +
      `${local ? ` (${local} your time)` : ""}? 🌙`,
  );
  const stage = el("div", "bedtime-stage");
  stage.setAttribute("aria-hidden", "true");
  const bed = el("span", "bed");
  bed.append(el("span", "bed-headboard"), el("span", "bed-footboard"), el("span", "bed-mattress"),
    el("span", "bed-pillow"), el("span", "bed-blanket"), el("span", "bed-leg bed-leg-left"),
    el("span", "bed-leg bed-leg-right"));
  // The same cartoon agent as in the chat, now heading to bed.
  const agent = el("span", "bed-agent");
  agent.append(cartoonFigure("agent"));
  const nightstand = el("span", "nightstand");
  const zs = el("span", "bed-z");
  ["z", "Z", "z"].forEach((letter) => zs.append(el("b", "", letter)));
  const clock = el("span", "alarm-clock");
  const clockFace = el("span", "alarm-face");
  clockFace.append(el("b", "alarm-time", clockTime), el("small", "alarm-period", clockPeriod));
  clock.append(el("span", "alarm-bell alarm-bell-left"), el("span", "alarm-bell alarm-bell-right"),
    clockFace, el("span", "alarm-foot alarm-foot-left"), el("span", "alarm-foot alarm-foot-right"));
  // Once the agent is asleep, Bruno the bouncer walks in to keep the room quiet.
  const bouncer = el("span", "bed-bouncer");
  bouncer.append(cartoonFigure("bouncer"));
  stage.append(el("span", "bedtime-stars"), el("span", "bedtime-moon"), nightstand, bed, agent, zs, clock, bouncer);
  const bouncerLine = el("p", "bedtime-bouncer");
  bouncerLine.append(el("b", "", "Bruno, the bouncer: "), document.createTextNode("Sorry, they're tired. 🤫"));
  const caption = el(
    "p",
    "bedtime-caption",
    "Today's free model calls are all used up. Meanwhile, please contact Priyojit directly.",
  );
  scene.append(banner, stage, bouncerLine, caption);
  return scene;
}

function playBedtime(scene) {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduced) {
    scene.className = "chat-message bedtime is-asleep";
    return;
  }
  if (!chatWidget.hidden) playSfx("yawn");
  setTimeout(() => {
    scene.classList.replace("is-signoff", "is-pulling");
    if (!chatWidget.hidden) playSfx("drag");
  }, 1600);
  setTimeout(() => scene.classList.replace("is-pulling", "is-tucking"), 3300);
  setTimeout(() => {
    scene.classList.replace("is-tucking", "is-asleep");
    if (!chatWidget.hidden) {
      playSfx("lullaby");
      playSnore(1.6);
    }
  }, 4500);
}

// At the daily refill (5:30 AM IST) an open page wakes up by itself, with no
// refresh from the visitor: once the server says the calls are back, the page
// reloads and the agents return with a fresh 0/10 session.
let wakeTimer = 0;
function scheduleWakeUp(wait) {
  if (wakeTimer) return;
  const resetAt = Date.parse(chatState.resetIso || "");
  const untilReset = Number.isFinite(resetAt) && resetAt > Date.now() ? resetAt - Date.now() + 5000 : 60000;
  wakeTimer = setTimeout(checkWakeUp, Math.min(wait ?? untilReset, 2 ** 31 - 1));
}

function checkWakeUp() {
  wakeTimer = 0;
  fetch("/api/session")
    .then((response) => response.json())
    .then((status) => {
      if (status.chatbot_available) window.location.reload();
      else scheduleWakeUp(60000); // not refilled yet: look again in a minute
    })
    .catch(() => scheduleWakeUp(60000));
}

function setChatbotAvailable(available, message) {
  if (available) return;
  const { ist, local } = wakeTimes();
  chatOffline.hidden = false;
  chatOffline.textContent = message ||
    "Today's LLM limit for this assistant has been exceeded. Please contact Priyojit directly for any details.";
  chatInput.disabled = true;
  chatInput.placeholder = `Sleeping until ${ist}${local ? ` (${local} your time)` : ""}`;
  chatForm.querySelector('button[type="submit"]').disabled = true;
  faqList.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  document.documentElement.classList.add("assistant-asleep");
  // The day's calls are spent: no session count (never "0/10"), just asleep.
  chatState.limit = 0;
  chatState.used = 0;
  setAll("[data-session-usage]", "Agents sleeping");
  setAll("[data-session-usage-short]", "Agents sleeping");
  setAll("[data-session-usage-long]", `Today's free calls are used up, so no questions can be asked until ${ist}.`);
  document.querySelectorAll(".header-usage").forEach((chip) => { chip.classList.add("is-spent"); });
  scheduleWakeUp();
  if (typeof lockChatDoor === "function") lockChatDoor();
  if (typeof settleDoorAsleep === "function") settleDoorAsleep();
  if (bedtimeShown) return;
  bedtimeShown = true;
  if (typeof wakeNudge === "function") wakeNudge();
  const scene = buildBedtimeScene();
  chatMessages.append(scene);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  playBedtime(scene);
}

// Session and site-wide counters. The server sizes each new session from the
// day's remaining free-model calls, so the limit can be anything from 1 to 12.
const chatState = {
  limit: 0,
  used: 0,
  idleTimeoutMs: 15 * 60 * 1000,
  minCharacters: 3,
  maxWords: 100,
  lastActivity: Date.now(),
  asked: false,
  busy: false,
  nudgeAfterMs: 2 * 60 * 1000,
  lastInteraction: Date.now(),
};

// The visitor's own time zone (from the browser; nothing is looked up).
const visitorTimeZone = (() => {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; }
})();
const visitorIsInIndia = visitorTimeZone === "Asia/Kolkata" || visitorTimeZone === "Asia/Calcutta" ||
  new Date().getTimezoneOffset() === -330;

function formatLocalReset(iso) {
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "";
  const time = moment.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const zone = new Intl.DateTimeFormat([], { timeZoneName: "short" })
    .formatToParts(moment).find((part) => part.type === "timeZoneName")?.value || visitorTimeZone;
  return `${time} ${zone}`;
}

function setAll(selector, text) {
  document.querySelectorAll(selector).forEach((element) => { element.textContent = text; });
}

function renderSessionUsage() {
  if (!chatState.limit) return;
  const used = Math.min(chatState.used, chatState.limit);
  setAll("[data-session-usage]", `${used}/${chatState.limit} calls used this session`);
  setAll("[data-session-usage-short]", `${used}/${chatState.limit}`);
  setAll(
    "[data-session-usage-long]",
    `${used}/${chatState.limit} calls used in your current chat session. A new session gets up to ` +
      `${chatState.limit} questions, fewer when today's free calls are nearly used up.`,
  );
  document.querySelectorAll(".header-usage").forEach((chip) => {
    chip.classList.toggle("is-spent", used >= chatState.limit);
  });
  if (used >= chatState.limit) showTiredCard();
}

function updateCallUsage(status) {
  if (typeof status.limit === "number" && status.limit > 0) chatState.limit = status.limit;
  if (typeof status.used === "number") {
    chatState.used = status.used;
  } else if (typeof status.remaining === "number" && chatState.limit) {
    chatState.used = Math.max(0, chatState.limit - status.remaining);
  }
  if (typeof status.nudge_after_seconds === "number") chatState.nudgeAfterMs = status.nudge_after_seconds * 1000;
  if (typeof status.idle_timeout_seconds === "number") {
    chatState.idleTimeoutMs = status.idle_timeout_seconds * 1000;
    setAll("[data-idle-minutes]", String(Math.round(status.idle_timeout_seconds / 60)));
  }
  if (typeof status.min_question_characters === "number") chatState.minCharacters = status.min_question_characters;
  if (typeof status.max_question_words === "number") chatState.maxWords = status.max_question_words;
  if (typeof status.max_question_characters === "number") chatInput.maxLength = status.max_question_characters;
  renderSessionUsage();
  updateInputMeter();

  // The day's call count is admin-only (admin panel); visitors see only when
  // the free calls refill.
  if (status.daily_resets_at) {
    chatState.resetIso = status.daily_resets_at;
    chatState.resetLabel = status.daily_resets_label;
    const ist = status.daily_resets_label.replace(/, .*$/, "");
    const local = formatLocalReset(status.daily_resets_at);
    setAll(
      "[data-daily-reset]",
      visitorIsInIndia || !local
        ? `Calls refill daily at ${ist}.`
        : `Calls refill daily at ${ist} (${local} your time).`,
    );
  }
  if (status.restarted === "idle" && status.restarted_message && chatState.asked) {
    showSessionNotice(status.restarted_message);
    chatState.asked = false;
  }
  if (status.chatbot_available === false) {
    setChatbotAvailable(false, status.unavailable_message);
  }
}

function refreshSession() {
  return fetch("/api/session")
    .then((response) => response.json())
    .then(updateCallUsage)
    .catch(() => {});
}

refreshSession().then(() => {
  if (!chatState.limit && !document.documentElement.classList.contains("assistant-asleep")) {
    setAll("[data-session-usage]", "Chat");
  }
});

// A note in the chat when the session ended (idle) and a new one began.
function showSessionNotice(text) {
  const notice = document.createElement("div");
  notice.className = "chat-message session-notice";
  notice.setAttribute("role", "status");
  notice.textContent = text;
  playSfx("notice");
  chatMessages.append(notice);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

// Idle detector: after the idle timeout without a question, end the session on
// the server (its conversation memory is dropped) and say so in the chat.
let endingSession = false;
function checkIdleSession() {
  if (!chatState.asked || endingSession || chatInput.disabled) return;
  if (Date.now() - chatState.lastActivity < chatState.idleTimeoutMs) return;
  endingSession = true;
  fetch("/api/session/end", { method: "POST" })
    .then((response) => response.json())
    .then((status) => {
      chatState.asked = false;
      updateCallUsage({ ...status, restarted: null });
      showSessionNotice(
        status.restarted_message ||
          "This chat session ended after a period of inactivity. A new session has started, so the earlier conversation context is gone.",
      );
    })
    .catch(() => {})
    .finally(() => { endingSession = false; });
}
setInterval(checkIdleSession, 30 * 1000);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") checkIdleSession();
});

// Links inside answers come from the model, so they are only rendered as links
// when they point somewhere trusted: Priyojit's profiles or an approved
// certificate site. Anything else is shown as plain text.
const TRUSTED_LINK_HOSTS = new Set(["linkedin.com", "www.linkedin.com", "github.com", "www.github.com"]);
const certificateHosts = new Set();

// The only same-site path an answer may link to: the resume PDF download.
const INTERNAL_LINKS = new Set(["/api/resume/download"]);

// Contact details in answers are clickable: an email opens the mail app
// (mailto:), a phone number dials (tel:), a web address opens (trusted hosts
// only, like every answer link). Other text stays plain.
const CONTACT_PATTERN = /([\w.+-]+@[\w-]+\.[\w.-]*[\w-])|(\+?\d(?:[ -]?\d){9,14})(?!\d)|((?:https?:\/\/|www\.)[^\s<>()\]]+|[\w-][\w.-]*\.(?:com|in|org|net|io|dev|ai|co)\/[^\s<>()\]]*)/gi;

// Link targets are rebuilt from these characters only (each one copied from
// the constant string, never from the text): a link can't carry a scheme,
// quotes, spaces or markup that the checks above did not allow.
const LETTERS_DIGITS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
const EMAIL_CHARS = `${LETTERS_DIGITS}.+-_@`;
const PHONE_CHARS = "+0123456789";
const URL_CHARS = `${LETTERS_DIGITS}-._~/%?=&#+:@!$,;*'()`;

function fromAllowedChars(value, allowed) {
  let rebuilt = "";
  for (const character of String(value)) {
    const position = allowed.indexOf(character);
    if (position < 0) return null;
    rebuilt += allowed.charAt(position);
  }
  return rebuilt;
}

function safeContactUrl(raw) {
  const email = raw.match(/^mailto:([\w.+-]+@[\w-]+\.[\w.-]*[\w-])$/i);
  if (email) {
    const address = fromAllowedChars(email[1], EMAIL_CHARS);
    return address ? `mailto:${address}` : null;
  }
  const phone = raw.match(/^tel:(\+?[\d -]{10,20})$/i);
  if (phone) {
    const number = fromAllowedChars(phone[1].replace(/[ -]/g, ""), PHONE_CHARS);
    return number ? `tel:${number}` : null;
  }
  return null;
}

function appendTextWithContacts(container, text) {
  let cursor = 0;
  for (const match of text.matchAll(CONTACT_PATTERN)) {
    const index = match.index ?? 0;
    const before = text[index - 1] || "";
    // A number glued to other digits or letters (an id, a version) is not a phone.
    if (match[2] && /[\w.]/.test(before)) continue;
    let value = match[0];
    let trailing = "";
    const punctuation = value.match(/[.,;:!?]+$/);
    if (punctuation) {
      trailing = punctuation[0];
      value = value.slice(0, -trailing.length);
    }
    let href = null;
    if (match[1]) href = safeContactUrl(`mailto:${value}`);
    else if (match[2]) href = safeContactUrl(`tel:${value}`);
    else href = safeExternalUrl(/^https?:\/\//i.test(value) ? value : `https://${value}`);
    if (!href) continue;
    container.append(document.createTextNode(text.slice(cursor, index)));
    const link = document.createElement("a");
    link.href = href;
    link.className = "contact-link";
    if (href.startsWith("https:")) {
      link.target = "_blank";
      link.rel = "noopener noreferrer nofollow";
    }
    link.textContent = value;
    container.append(link);
    if (trailing) container.append(document.createTextNode(trailing));
    cursor = index + match[0].length;
  }
  container.append(document.createTextNode(text.slice(cursor)));
}

function safeExternalUrl(raw) {
  // The same-site path is returned from the constant set, not from `raw`.
  const internal = [...INTERNAL_LINKS].find((path) => path === raw);
  // Tagged so the admin panel can tell downloads from chat answers apart.
  if (internal) return `${internal}?from=answer`;
  const contact = safeContactUrl(raw);
  if (contact) return contact;
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || parsed.username || parsed.password) return null;
  const host = parsed.hostname.toLowerCase();
  // The host comes from the trusted lists and the rest is copied character by
  // character from URL_CHARS, so the answer's own text never becomes the link.
  const trusted = [...TRUSTED_LINK_HOSTS, ...certificateHosts].find((name) => name === host);
  if (!trusted) return null;
  const rest = fromAllowedChars(`${parsed.pathname}${parsed.search}${parsed.hash}`, URL_CHARS);
  return rest === null ? null : `https://${trusted}${rest}`;
}

// Citation links always point at this site's own page route, rebuilt from the
// page number instead of trusting a URL from the response.
// Citations open the built-in PDF viewer at the cited page and highlight the
// cited text: the whole retrieved passage when the server sent one, otherwise
// the sentence the citation is attached to (matched fuzzily). It is one
// document, so every link highlights all the passages the answer cites at once,
// on whichever pages they are, and opens at the one clicked ("[S1][S2]" back to
// back is one link). The passages go in the URL fragment (#p=..&q=..), which is
// never sent to the server, so long passages cannot make the request too large.
const MAX_QUOTE_CHARS = 2000;

const validPage = (source) => {
  const page = Number(source.page);
  return Number.isInteger(page) && page >= 1 && page <= 999;
};

function citationPath(clicked, claim = "", others = []) {
  const first = clicked.filter(validPage);
  if (!first.length) return null;
  const clean = (value) => value.replace(/[*`_#>]/g, " ").replace(/\[[SP]\d+\]/g, " ").replace(/\s+/g, " ").trim();
  const hash = new URLSearchParams();
  const seen = new Set();
  const add = (source, fallback) => {
    const quote = typeof source.quote === "string" && source.quote.trim() ? source.quote : fallback;
    const text = clean(quote).slice(0, MAX_QUOTE_CHARS);
    if (!text || seen.has(`${source.page}|${text}`)) return;
    seen.add(`${source.page}|${text}`);
    hash.append("p", String(source.page));
    hash.append("q", text);
  };
  first.forEach((source) => add(source, claim)); // the clicked passages come first
  others.filter(validPage).forEach((source) => add(source, "")); // the rest of the answer's
  const query = new URLSearchParams({ page: String(first[0].page) });
  return `/resume/viewer?${query}${hash.toString() ? `#${hash}` : ""}`;
}

function appendInlineMarkdown(container, text, sourceMap) {
  const pattern = /(\[([^\]]+)\]\((https?:\/\/[^)\s]+|\/api\/resume\/download|mailto:[^)\s]+|tel:[^)]+)\))|(\[S\d+\])|(\*\*[^*]+\*\*)|(\*[^*]+\*)|(`[^`]+`)/g;
  let cursor = 0;
  let claimStart = 0; // the claim a citation backs: text since the previous citation
  const nextCitation = /\[S\d+\]/y; // sticky: only a marker right where the last one ends
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index < cursor) continue; // already part of a "[S1][S2]" run
    let matched = match[0];
    if (match[4]) {
      // "[S1][S2]": one link, all cited passages highlighted together. One
      // marker per regex match (no nested repetition); the rest are appended.
      nextCitation.lastIndex = index + matched.length;
      for (let more = nextCitation.exec(text); more; more = nextCitation.exec(text)) {
        matched += more[0];
      }
    }
    appendTextWithContacts(container, text.slice(cursor, index));
    if (match[4]) {
      const ids = [...new Set(matched.match(/S\d+/g))];
      const cited = ids.map((id) => sourceMap.get(id)).filter(Boolean);
      const claim = text.slice(claimStart, index);
      claimStart = index + matched.length;
      const others = [...sourceMap.values()].filter((source) => !ids.includes(source.id));
      const path = cited.length ? citationPath(cited, claim, others) : null;
      if (path) {
        const pages = [...new Set(cited.map((source) => source.page))];
        const pageLabel = `${pages.length > 1 ? "pages" : "page"} ${pages.join(", ")}`;
        const link = document.createElement("a");
        link.className = "citation-link";
        link.href = path;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.title = `${cited.map((source) => source.id).join(", ")} · Resume ${pageLabel}`;
        link.setAttribute("aria-label", `Open ${cited.length > 1 ? "citations" : "citation"} ${cited.map((source) => source.id).join(", ")} on resume ${pageLabel} in the resume viewer (new tab)`);
        link.textContent = "↗";
        container.append(link);
      } else {
        container.append(document.createTextNode(matched));
      }
    } else if (match[1]) {
      const href = safeExternalUrl(match[3]);
      if (href) {
        const link = document.createElement("a");
        link.href = href;
        if (!/^(?:mailto|tel):/.test(href)) {
          link.target = "_blank";
          link.rel = "noopener noreferrer nofollow";
        }
        link.textContent = match[2];
        container.append(link);
      } else {
        container.append(document.createTextNode(match[2]));
      }
    } else if (match[5]) {
      const strong = document.createElement("strong");
      appendTextWithContacts(strong, match[5].slice(2, -2));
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
    cursor = index + matched.length;
  }
  appendTextWithContacts(container, text.slice(cursor));
}

// "[S1, S2,S3]", "[S1-S3]", "[S1] [S2]" -> "[S1][S2][S3]" (one link per marker).
function normalizeCitations(text) {
  return String(text)
    .replace(/\[\s*([SP])\s*(\d+)((?:\s*(?:,|;|-|–|—|and|&)\s*(?:[SP]\s*)?\d+)*)\s*\]/g, (_m, kind, first, rest) => {
      const markers = [`${kind}${first}`];
      let lastKind = kind;
      let last = Number(first);
      for (const [, sep, itemKind, num] of rest.matchAll(/(,|;|-|–|—|and|&)\s*(?:([SP])\s*)?(\d+)/g)) {
        const k = itemKind || lastKind;
        const n = Number(num);
        if (/[-–—]/.test(sep) && k === lastKind && n > last && n - last <= 12) {
          for (let step = last + 1; step <= n; step += 1) markers.push(`${k}${step}`);
        } else {
          markers.push(`${k}${n}`);
        }
        lastKind = k;
        last = n;
      }
      return [...new Set(markers)].map((marker) => `[${marker}]`).join("");
    })
    .replace(/(\[[SP]\d+\])\s+(?=\[[SP]\d+\])/g, "$1");
}

// What each answer said (Markdown + sources), for the chat PDF export.
const transcriptData = new WeakMap();

// Copied answers (like the chat PDF) leave citations out: their viewer links
// expire, so a note points to the resume instead.
const COPY_SOURCES_NOTE =
  "Source citations are not included, since their links will expire. For ease, please look at the resume for the details:";

// The answer as the chat shows it: HTML (headings, lists, bold, links) and plain
// text with line breaks, "•" bullets and links written out. Citations are
// dropped and the note with the resume link is added at the end.
function clipboardFormats(content) {
  const escapeHtml = (value) => value.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const inline = (node) => {
    let html = "";
    let plain = "";
    node.childNodes.forEach((child) => {
      if (child.nodeType === Node.TEXT_NODE) {
        html += escapeHtml(child.textContent);
        plain += child.textContent;
        return;
      }
      if (child.nodeType !== Node.ELEMENT_NODE) return;
      const tag = child.tagName.toLowerCase();
      if (tag === "a") {
        if (child.classList.contains("citation-link")) return; // citations are left out
        html += `<a href="${escapeHtml(child.href)}">${escapeHtml(child.textContent)}</a>`;
        // An email, phone number or address shown as itself is not repeated.
        const shownAsItself = /^(?:mailto|tel):/.test(child.getAttribute("href") || "")
          || child.classList.contains("contact-link");
        plain += shownAsItself ? child.textContent : `${child.textContent} (${child.href})`;
        return;
      }
      const inner = inline(child);
      const wrap = { strong: "strong", b: "strong", em: "em", i: "em", code: "code" }[tag];
      html += wrap ? `<${wrap}>${inner.html}</${wrap}>` : inner.html;
      plain += inner.plain;
    });
    return { html, plain };
  };
  const htmlParts = [];
  const plainParts = [];
  content.childNodes.forEach((block) => {
    if (block.nodeType === Node.TEXT_NODE) {
      if (block.textContent.trim()) {
        htmlParts.push(`<p>${escapeHtml(block.textContent.trim())}</p>`);
        plainParts.push(block.textContent.trim());
      }
      return;
    }
    if (block.nodeType !== Node.ELEMENT_NODE) return;
    const tag = block.tagName.toLowerCase();
    if (tag === "ul" || tag === "ol") {
      const items = [...block.children].map((li, index) => ({ ...inline(li), index }));
      htmlParts.push(`<${tag}>${items.map((item) => `<li>${item.html.trim()}</li>`).join("")}</${tag}>`);
      plainParts.push(items.map((item) => `${tag === "ol" ? `${item.index + 1}.` : "•"} ${item.plain.trim()}`).join("\n"));
    } else if (/^h[1-6]$/.test(tag)) {
      const heading = inline(block);
      htmlParts.push(`<h3>${heading.html.trim()}</h3>`);
      plainParts.push(heading.plain.trim());
    } else {
      const paragraph = inline(block);
      htmlParts.push(`<p>${paragraph.html.trim()}</p>`);
      plainParts.push(paragraph.plain.trim());
    }
  });
  // A removed citation can leave "word ." or "word  ," behind.
  const tidy = (value) => value.replace(/ {2,}/g, " ").replace(/ +([.,;:!?])/g, "$1");
  const resumeUrl = new URL("/api/resume/download?from=copied", window.location.origin).href;
  htmlParts.push(
    `<p><em>${escapeHtml(COPY_SOURCES_NOTE)} <a href="${escapeHtml(resumeUrl)}">Resume PDF</a></em></p>`,
  );
  const body = tidy(plainParts.filter(Boolean).join("\n\n")).replace(/[ \t]+\n/g, "\n").trim()
    || (content.textContent || "").trim();
  const plain = `${body}\n\n${COPY_SOURCES_NOTE} ${resumeUrl}`;
  const html = `<div style="font-family:Segoe UI,Arial,sans-serif;font-size:11pt;line-height:1.5">${tidy(htmlParts.join(""))}</div>`;
  return { html, plain };
}

function copyButton(content) {
  const button = document.createElement("button");
  button.className = "copy-button";
  button.type = "button";
  button.textContent = "⧉ Copy";
  button.setAttribute("aria-label", "Copy this answer");
  button.addEventListener("click", () => {
    const { html, plain } = clipboardFormats(content);
    const text = plain;
    const done = (label) => {
      button.textContent = label;
      window.setTimeout(() => { button.textContent = "⧉ Copy"; }, 1600);
    };
    if (navigator.clipboard && window.isSecureContext && window.ClipboardItem) {
      // Formatted for Word, Docs, Gmail, Notion; structured text for plain editors.
      const item = new ClipboardItem({
        "text/html": new Blob([html], { type: "text/html" }),
        "text/plain": new Blob([plain], { type: "text/plain" }),
      });
      navigator.clipboard.write([item]).then(
        () => done("✓ Copied"),
        () => navigator.clipboard.writeText(plain).then(() => done("✓ Copied"), () => done("Copy failed")),
      );
    } else if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(() => done("✓ Copied"), () => done("Copy failed"));
    } else {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      done(ok ? "✓ Copied" : "Copy failed");
    }
    playSfx("done");
  });
  return button;
}

// Felix and Fern, the feedback agents (a male and a female voice): thumbs up or
// down under every answer. A thumbs down needs a reason; votes go to
// POST /api/feedback (app.feedback, PostgreSQL).
const FELIX_SAYS = "Hello, I'm Felix, one of the two feedback agents. Under every answer you'll find a thumbs up and a thumbs down. A thumbs up tells Priyojit the answer helped. Press thumbs down and my sister Fern or I will ask you what went wrong, because without a reason we can't help fix it.";
const FERN_SAYS = "And I'm Fern, the other feedback agent. We keep each rating with its question and answer, even a question Officer Signal stopped at the gate, so Priyojit can see whether the block was fair. Whoever answered you, a brother or a sister agent, the matching one of us comes to ask.";
const feedbackAgent = () => (document.documentElement.dataset.persona === "female"
  ? { name: "Fern", female: true }
  : { name: "Felix", female: false });
const feedbackAsk = (name) => `${name} here, the feedback agent. Sorry it missed! What went wrong? Please tell me, so the next answer is better.`;
const FEEDBACK_MIN = 3;
const FEEDBACK_MAX = 500;

function sendFeedback(answerId, rating, comment) {
  return fetch("/api/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ answer_id: answerId, rating, comment }),
  }).then(async (response) => {
    if (response.ok) return;
    let message = "Your rating could not be saved. Please try again.";
    try {
      const data = await response.json();
      if (typeof data.detail === "string") message = data.detail;
    } catch { /* keep the default message */ }
    throw new Error(message);
  });
}

function addFeedback(message, answerId) {
  if (!answerId || message.querySelector(".feedback-bar")) return;
  const bar = document.createElement("div");
  bar.className = "feedback-bar";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Rate this answer");
  const status = document.createElement("span");
  status.className = "feedback-status";
  status.setAttribute("aria-live", "polite");
  const button = (rating, label, aria) => {
    const item = document.createElement("button");
    item.type = "button";
    item.className = `feedback-button feedback-${rating}`;
    item.textContent = label;
    item.setAttribute("aria-label", aria);
    item.setAttribute("aria-pressed", "false");
    return item;
  };
  const upButton = button("up", "👍", "Good answer");
  const downButton = button("down", "👎", "Bad answer: tell us why");
  const choose = (rating) => {
    upButton.setAttribute("aria-pressed", String(rating === "up"));
    downButton.setAttribute("aria-pressed", String(rating === "down"));
  };
  let form = null;
  const closeForm = () => { if (form) { form.remove(); form = null; } };

  upButton.addEventListener("click", () => {
    closeForm();
    status.textContent = "Saving…";
    sendFeedback(answerId, "up", "").then(() => {
      choose("up");
      status.textContent = `Thanks! ${feedbackAgent().name} noted it.`;
      playSfx("done");
    }, (error) => { status.textContent = error.message; });
  });

  downButton.addEventListener("click", () => {
    if (form) { form.querySelector("textarea").focus(); return; }
    status.textContent = "";
    form = document.createElement("form");
    form.className = "feedback-form";
    const agent = feedbackAgent();
    const figure = cartoonFigure("feedback");
    figure.classList.add("feedback-figure");
    figure.classList.toggle("is-female", agent.female);
    const ask = document.createElement("p");
    ask.className = "feedback-ask";
    ask.id = `feedback-ask-${answerId}`;
    ask.textContent = feedbackAsk(agent.name);
    const reason = document.createElement("textarea");
    reason.required = true;
    reason.minLength = FEEDBACK_MIN;
    reason.maxLength = FEEDBACK_MAX;
    reason.rows = 3;
    reason.placeholder = "For example: it missed my question, a detail is wrong, it shouldn't have been blocked…";
    reason.setAttribute("aria-describedby", ask.id);
    reason.setAttribute("aria-label", "Why was this answer bad? (required)");
    const actions = document.createElement("div");
    actions.className = "feedback-actions";
    const send = document.createElement("button");
    send.type = "submit";
    send.textContent = "Send feedback";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "quiet";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", closeForm);
    const error = document.createElement("p");
    error.className = "feedback-error";
    error.setAttribute("aria-live", "polite");
    actions.append(send, cancel);
    const body = document.createElement("div");
    body.className = "feedback-body";
    body.append(ask, reason, actions, error);
    form.append(figure, body);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const comment = reason.value.trim();
      if (comment.length < FEEDBACK_MIN) {
        error.textContent = "Please write a few words about what went wrong.";
        reason.focus();
        return;
      }
      send.disabled = true;
      error.textContent = "";
      sendFeedback(answerId, "down", comment).then(() => {
        closeForm();
        choose("down");
        status.textContent = `Thanks for telling us. ${agent.name} passed it to Priyojit.`;
      }, (problem) => {
        send.disabled = false;
        error.textContent = problem.message;
      });
    });
    bar.after(form);
    reason.focus();
  });

  bar.append(upButton, downButton, status);
  const copy = message.querySelector(".copy-button");
  if (copy) copy.after(bar);
  else message.append(bar);
}

function renderMarkdown(container, text, sources = []) {
  text = normalizeCitations(text);
  const message = container.closest(".chat-message");
  if (message) transcriptData.set(message, { text, sources });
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
  plan: "🔍 Deduction",
  search: "Search",
  evidence: "Evidence",
  draft: "Draft",
  verify: "Verify",
  usage: "LLM calls",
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
  const sendButton = chatForm.querySelector('button[type="submit"]');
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

// Error codes from the server that mean "the agent is down" (shown with a fever).
const FEVER_CODES = new Set(["tool_error", "agent_error", "service_error"]);

async function askQuestion(question) {
  addMessage(question, "user");
  playSfx("send");
  setHarness("red", "Checking your question…");
  const pending = addMessage("Thinking…", "assistant");
  startThinking(pending);
  postmanDelivers(pending); // every question is carried over by the postman
  const content = pending.querySelector(".message-content");
  const sendButton = chatForm.querySelector('button[type="submit"]');
  sendButton.disabled = true;
  chatInput.disabled = true;
  chatState.busy = true;

  try {
    await fetch("/api/session");
    await new Promise((resolve, reject) => {
      const address = new URL("/api/chat/stream", window.location.href);
      address.protocol = address.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(address);
      let streamedText = "";
      let settled = false;
      let refused = false;
      const fail = (message) => {
        if (settled) return;
        settled = true;
        reject(new Error(message || "The assistant could not answer right now."));
      };

      socket.addEventListener("open", () => {
        socket.send(JSON.stringify({ question }));
      });
      // Events play in order with short beats in between, so the assistant
      // visibly thinks through each step before it starts answering.
      let stage = Promise.resolve();
      let finished = false;
      let talking = false;
      let renderQueued = false;
      const later = (action, pause = 0) => {
        stage = stage.then(action).then(() => wait(pause)).catch((error) => fail(error?.message));
      };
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
          // The question is in the queue: the postman carries it to the agent.
          content.textContent = payload.position > 0
            ? `You're #${payload.position + 1} in the queue; the postman is bringing your question over…`
            : "The postman is bringing your question over…";
          postmanDelivers(pending);
        } else if (payload.type === "step") {
          if (payload.blocked && !refused) {
            refused = true;
            later(() => {
              addThoughtStep(pending, payload);
              harnessDone("refused");
              pending.classList.remove("is-pondering");
              setMood(pending, "shocked");
              return swapText(content, () => { content.textContent = payload.detail; });
            }, 650);
            later(() => {
              setMood(pending, "angry");
              pending.classList.add("is-refused");
            }, 700);
            return;
          }
          later(() => {
            addThoughtStep(pending, payload);
            harnessForStep(payload.stage);
            if (talking) return undefined;
            if (payload.stage === "plan") becomeSherlock(pending); // deducing the parts
            startThinking(pending); // each intermediate step: still thinking
            return swapText(content, () => { content.textContent = payload.detail; });
          }, STEP_BEAT_MS);
        } else if (payload.type === "token") {
          // Render as it streams (bold, bullets, links); citation markers become
          // clickable when the final "complete" event brings the sources.
          streamedText += payload.text;
          if (!talking) {
            talking = true;
            if (!refused) {
              later(() => {
                pending.classList.remove("is-pondering");
                setMood(pending, "idea"); // the "aha" before answering
              }, 750);
            }
            later(() => {
              if (!refused) {
                setMood(pending, "talking");
                setHarness("green", "Go! Writing the answer…");
              }
              return swapText(content, () => renderMarkdown(content, streamedText, []));
            });
          } else if (!renderQueued) {
            renderQueued = true;
            later(() => {
              renderQueued = false;
              renderMarkdown(content, streamedText, []);
              chatMessages.scrollTop = chatMessages.scrollHeight;
            });
          }
        } else if (payload.type === "complete") {
          finished = true;
          later(() => {
            updateCallUsage({ remaining: payload.calls_remaining });
            chatState.asked = true;
            chatState.lastActivity = Date.now();
            if (!pending.querySelector(".thought-process") && payload.steps) {
              payload.steps.forEach((step) => addThoughtStep(pending, step));
            }
            pending.classList.remove("is-pondering");
            const show = () => renderMarkdown(content, payload.answer, payload.sources);
            if (talking) return show();
            return swapText(content, show);
          }, payload.blocked ? 0 : 900);
          later(() => {
            if (payload.blocked) {
              setMood(pending, "angry");
              pending.classList.add("is-refused");
            } else {
              setMood(pending, "happy");
              playSfx("done");
            }
            addFeedback(pending, payload.answer_id);
            readAloud(pending, payload.answer, payload.blocked ? "angry" : "happy");
            harnessDone(payload.blocked ? "refused" : "done");
            settled = true;
            resolve();
            socket.close();
          });
        } else if (payload.type === "error") {
          finished = true;
          later(() => {
            if (typeof payload.calls_remaining === "number") {
              updateCallUsage({ remaining: payload.calls_remaining });
            }
            if (payload.code === "session_idle") {
              // The old session ended (idle); the page starts a new one.
              settled = true;
              const error = new Error(payload.message);
              error.sessionEnded = true;
              reject(error);
              socket.close();
              return;
            }
            if (/LLM limit/.test(payload.message || "")) {
              setChatbotAvailable(false, payload.message);
            }
            if (payload.code === "overloaded" || payload.code === "model_busy" || FEVER_CODES.has(payload.code)) {
              // Server busy, every model key rate-limited, or the agent is down:
              // a countdown, then the same question can be sent again (free).
              settled = true;
              const error = new Error(payload.message);
              error.retryAfter = Number(payload.retry_after) || 30;
              error.fever = FEVER_CODES.has(payload.code);
              reject(error);
              socket.close();
              return;
            }
            fail(payload.message);
            socket.close();
          });
        }
      });
      socket.addEventListener("error", () => {
        fail("The live connection failed. Please try again.");
      });
      socket.addEventListener("close", () => {
        if (!settled && !finished) fail("The live connection closed before the answer finished.");
      });
    });
  } catch (error) {
    if (error.retryAfter) {
      showOverloaded(pending, content, question, error.message, error.retryAfter);
      // The agent is down with a fever (tool, agent or service failure), or
      // apologetic when the model keys are only busy.
      pending.classList.remove("is-pondering");
      setMood(pending, error.fever ? "fever" : "sorry");
      harnessDone("error");
      readAloud(pending, error.message, error.fever ? "fever" : "sorry");
      return;
    }
    if (error.sessionEnded) {
      // Keep the question so it can be sent again in the new session.
      pending.remove();
      chatState.asked = false;
      showSessionNotice(error.message);
      chatInput.value = question;
    } else if (/calls for this session has expired/.test(error.message || "")) {
      pending.remove();
      chatState.used = chatState.limit;
      renderSessionUsage(); // shows the tired agent and its brother
      chatInput.value = question;
    } else {
      pending.classList.add("is-error");
      pending.classList.remove("is-pondering");
      setMood(pending, "sorry");
      harnessDone("error");
      content.textContent = error.message || "The assistant could not answer right now.";
      readAloud(pending, content.textContent, "sorry");
    }
  } finally {
    chatState.busy = false;
    noteChatActivity();
    const offline = !chatOffline.hidden;
    const coolingDown = pending.classList.contains("is-busy");
    chatInput.disabled = offline || sessionSpent();
    updateInputMeter();
    sendButton.disabled = sendButton.disabled || offline || coolingDown;
    if (!offline) chatInput.focus();
    refreshSession();
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }
}

// Live input rules, matching the server: at least N characters (spaces don't
// count), some letters (not only numbers or symbols), at most M words.
const inputCount = document.querySelector("#chat-input-count");
const inputHint = document.querySelector("#chat-input-hint");

// English only for now; the same rule as english_only_response() on the server.
const FOREIGN_WORDS = new Set((
  "qué que cuál cuáles dónde donde cómo como quién quien él es su sus los las una " +
  "del por para tiene trabaja trabajó habilidades experiencia empresa cuántos " +
  "quel quelle quels quelles est il où comment ses les des une dans avec travaille " +
  "compétences expérience entreprise combien qui " +
  "wie welche ist seine hat wo und der das mit arbeitet fähigkeiten erfahrung " +
  "firma wer wieviel viele " +
  "qual quais onde ele dele suas sono dove lui sue quali competenze esperienza " +
  "kya hai hain kaha kahan kaun kaise unka uska unke uske usne unhone mein nahi " +
  "aap batao bataiye kitne kitna kab karte kiya tha"
).split(" "));
const ENGLISH_WORDS = new Set((
  "the is are was were what which who where how why when does did do he his him " +
  "has have had at in of and for with about tell me can could you your skills " +
  "skill work worked works experience projects project resume a an to on any " +
  "much many years year company role built build know give show list"
).split(" "));

function isNotEnglish(value) {
  const letters = [...value].filter((char) => /\p{L}/u.test(char));
  if (!letters.length) return false;
  const latin = letters.filter((char) => char.charCodeAt(0) < 128 || (char >= "À" && char <= "ɏ")).length;
  if (latin / letters.length < 0.5) return true;
  const words = (value.match(/\p{L}+/gu) || []).map((word) => word.toLowerCase());
  const foreign = words.filter((word) => FOREIGN_WORDS.has(word)).length;
  const english = words.filter((word) => ENGLISH_WORDS.has(word)).length;
  return foreign >= 2 && foreign > 2 * english;
}

function questionProblem(value) {
  const withoutLinks = value
    .replace(/!?\[([^\]\n]*)\]\([^)]*\)/g, "$1")
    .replace(/(?:\b(?:https?|ftp|wss?):\/\/|\bwww\.|\b(?:javascript|vbscript|data|file):)[^\s<>"]*/gi, "");
  const visible = withoutLinks.replace(/\s/g, "").length;
  const words = value.trim() ? value.trim().split(/\s+/).length : 0;
  if (visible < chatState.minCharacters) return { visible, words, problem: "short" };
  if (!/\p{L}/u.test(withoutLinks)) return { visible, words, problem: "letters" };
  if (words > chatState.maxWords) return { visible, words, problem: "long" };
  if (isNotEnglish(withoutLinks)) return { visible, words, problem: "language" };
  return { visible, words, problem: "" };
}

function updateInputMeter() {
  if (!inputCount) return;
  const { visible, words, problem } = questionProblem(chatInput.value);
  if (visible < chatState.minCharacters) {
    inputCount.textContent = `${visible}/${chatState.minCharacters} characters`;
  } else {
    inputCount.textContent = `${words}/${chatState.maxWords} words`;
  }
  inputCount.classList.toggle("is-short", problem === "short");
  inputCount.classList.toggle("is-over", problem === "long");
  const hints = {
    short: chatInput.value.trim() ? `Type at least ${chatState.minCharacters} characters (spaces don't count).` : "",
    letters: "Please use words — numbers, symbols or links alone can't be answered.",
    long: `Please keep it to ${chatState.maxWords} words or fewer.`,
    language: "I can respond in English only. Please ask your question in English.",
    "": "",
  };
  inputHint.textContent = hints[problem];
  chatForm.querySelector('button[type="submit"]').disabled = Boolean(problem) || chatInput.disabled;
}

chatInput.addEventListener("input", updateInputMeter);

chatForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = chatInput.value.trim();
  if (!question || chatInput.disabled || questionProblem(question).problem) {
    updateInputMeter();
    return;
  }
  chatInput.value = "";
  updateInputMeter();
  chatState.lastActivity = Date.now();
  askQuestion(question);
});

// ---- Voice input (English only) ---------------------------------------------------
// The browser's own speech recognition (Chrome, Edge, Safari; Firefox has none).
// Words appear in the box as they are heard; it stops after a pause, tidies the
// text, and Echo shows his note and waits. Nothing is sent until the visitor
// presses Enter (also while still speaking) or the Send button.
const SpeechRecognitionApi = window.SpeechRecognition || window.webkitSpeechRecognition;
const micButton = document.querySelector("#chat-mic");
const voiceNote = document.querySelector("#chat-voice-note");
const IS_SAFARI = /^((?!chrome|chromium|android|crios|edg).)*safari/i.test(navigator.userAgent);
const VOICE_SILENCE_MS = 2200; // pause after speech before it stops
const VOICE_NO_SPEECH_MS = 8000; // nothing heard at all
const ENGLISH_REGIONS = new Set(["US", "GB", "IN", "AU", "CA", "NZ", "IE", "ZA", "SG", "PH", "NG", "KE", "PK", "LK", "BD", "MY", "HK"]);

// Predict which English to listen for: the visitor's own English locale first
// (en-GB, en-US...), else English for their region (hi-IN -> en-IN), else
// Indian English, the site's main audience. The accent model matters for accuracy.
function voiceLocale() {
  const languages = navigator.languages?.length ? navigator.languages : [navigator.language || ""];
  const english = languages.find((tag) => /^en-[A-Z]{2}$/i.test(tag));
  if (english) return `en-${english.slice(3).toUpperCase()}`;
  for (const tag of languages) {
    const region = (tag.split("-")[1] || "").toUpperCase();
    if (ENGLISH_REGIONS.has(region)) return `en-${region}`;
  }
  return "en-IN";
}

// Resume words that speech engines tend to split or mishear.
const VOICE_TERMS = [
  [/\blang\s*chain\b/gi, "LangChain"], [/\blang\s*graph\b/gi, "LangGraph"],
  [/\blang\s*smith\b/gi, "LangSmith"], [/\bgraph\s*rag\b/gi, "GraphRAG"],
  [/\b(?:rag|r a g|rack)\b(?=\s+(?:pipeline|system|systems|project|projects|application|applications|based)\b)/gi, "RAG"],
  [/\brag\b/g, "RAG"], [/\be\s*pam\b/gi, "EPAM"], [/\bfast\s*api\b/gi, "FastAPI"],
  [/\bpie?\s*torch\b/gi, "PyTorch"], [/\btensor\s*flow\b/gi, "TensorFlow"],
  [/\bopen\s*cv\b/gi, "OpenCV"], [/\bgen\s*a\.?\s*i\b/gi, "GenAI"],
  [/\bl\s*l\s*m(s?)\b/gi, "LLM$1"], [/\bm\s*c\s*p\b/gi, "MCP"], [/\ba\s*2\s*a\b/gi, "A2A"],
  [/\ba\s*w\s*s\b/gi, "AWS"], [/\bg\s*c\s*p\b/gi, "GCP"], [/\bazure\b/gi, "Azure"],
  [/\byolo\b/gi, "YOLO"], [/\bkubernetes\b/gi, "Kubernetes"], [/\bdocker\b/gi, "Docker"],
  [/\bpython\b/gi, "Python"], [/\baccenture\b/gi, "Accenture"],
  [/\b(?:priyo\s*jit|priya\s*jit|preo\s*jit|priyajeet|priyojeet|priyajit)\b/gi, "Priyojit"],
  [/\bc\s*v\b/gi, "CV"], [/\bresum(?:e|ay)\b/gi, "resume"],
];
const QUESTION_START = /^(what|which|who|whom|whose|where|when|why|how|is|are|was|were|do|does|did|can|could|has|have|had|will|would|should|may)\b/i;

function tidyTranscript(text) {
  let tidy = ` ${text} `
    .replace(/\s+question mark\b/gi, "?")
    .replace(/\s+exclamation (?:mark|point)\b/gi, "!")
    .replace(/\s+full stop\b/gi, ".")
    .replace(/\s+comma\b/gi, ",");
  for (const [pattern, replacement] of VOICE_TERMS) tidy = tidy.replace(pattern, replacement);
  tidy = tidy
    .replace(/\s+([?!.,])/g, "$1")
    .replace(/\bi\b/g, "I")
    .replace(/\s+/g, " ")
    .trim();
  if (!tidy) return "";
  tidy = tidy[0].toUpperCase() + tidy.slice(1);
  if (!/[?!.]$/.test(tidy)) tidy += QUESTION_START.test(tidy) ? "?" : "";
  return tidy;
}

// Several alternatives come back for each phrase; take the engine's best unless
// another, nearly as confident, names more resume terms (e.g. "LangChain").
function bestAlternative(result) {
  const termHits = (text) => VOICE_TERMS.reduce((hits, [pattern]) => hits + ((text.match(pattern) || []).length), 0);
  let best = result[0];
  for (let index = 1; index < result.length; index += 1) {
    const option = result[index];
    const closeEnough = (best.confidence || 0) - (option.confidence || 0) < 0.08;
    if (closeEnough && termHits(option.transcript) > termHits(best.transcript)) best = option;
  }
  return best.transcript;
}

const voice = { recognition: null, listening: false, before: "", heard: "", interim: "", silenceTimer: 0, startedAt: 0, locale: voiceLocale(), retriedLocale: false, blocked: false };

function setVoiceHint(text) {
  if (inputHint) inputHint.textContent = text;
}

// Echo, the listener agent, comes into the chat while the visitor speaks: he
// listens, writes the words on his notepad, and hands the note to Percy the
// postman when it's sent. Without microphone permission he can't hear, and says so.
const ECHO_STATES = ["listening", "noting", "noted", "handed", "missed", "deaf", "ready"];
const echo = { message: null };
const ECHO_DEAF = "I can't hear you, so I can't take your question down: this site doesn't have permission to use your microphone. To ask by voice, allow the microphone for this site (the 🔒 or 🎤 icon in the address bar, or your browser's site settings), then press the mic again. Or simply type your question.";
const ECHO_DEAF_SAFARI = " In Safari, Dictation must also be turned on in your device's keyboard settings.";

function echoSays(text, state) {
  let message = echo.message;
  if (!message || !message.isConnected) {
    message = document.createElement("div");
    message.className = "chat-message assistant-message listener-message has-figure";
    message.setAttribute("role", "status");
    const name = document.createElement("strong");
    name.className = "listener-name";
    name.textContent = "Echo · news reporter";
    const content = document.createElement("div");
    content.className = "message-content";
    message.append(cartoonFigure("listener"), name, content);
    chatMessages.append(message);
    echo.message = message;
  }
  ECHO_STATES.forEach((name) => message.classList.toggle(`is-${name}`, name === state));
  message.querySelector(".message-content").textContent = text;
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

// A new dictation gets a fresh Echo; one whose note was never sent steps aside.
function echoArrives() {
  if (echo.message && !echo.message.classList.contains("is-handed")) echo.message.remove();
  echo.message = null;
  playSfx("step");
}

// He arrives and snaps a photo with his own (cartoon) press camera: a flash and
// a shutter click. The visitor's camera is never used.
function echoSnaps() {
  const message = echo.message;
  if (!message) return;
  message.classList.add("is-snapping");
  setTimeout(() => playSfx("shutter"), 350);
  setTimeout(() => message.classList.remove("is-snapping"), 1200);
}

// The visitor started talking: the camera goes down and the pencil comes out.
function echoStartsWriting() {
  if (!voice.listening || !echo.message?.classList.contains("is-listening")) return;
  echo.message.classList.remove("is-snapping");
  echoSays("Taking it down…", "noting");
}

function echoLeaves() {
  echo.message?.remove();
  echo.message = null;
}

function echoCantHear(error) {
  if (echo.message?.classList.contains("is-handed")) echo.message = null;
  echoSays(ECHO_DEAF + (IS_SAFARI && error === "service-not-allowed" ? ECHO_DEAF_SAFARI : ""), "deaf");
  setMood(echo.message, "sorry");
}

function setMicBlocked(blocked) {
  voice.blocked = blocked;
  micButton.classList.toggle("is-blocked", blocked);
  micButton.setAttribute("aria-disabled", String(blocked));
  const label = blocked ? "Voice input needs microphone permission" : "Ask by voice (English only)";
  micButton.title = label;
  micButton.setAttribute("aria-label", label);
}

async function micPermission() {
  try {
    return (await navigator.permissions.query({ name: "microphone" })).state;
  } catch {
    return "unknown"; // no Permissions API for the microphone (older Safari)
  }
}

// Blocked on arrival: the mic is shown disabled. Allowed later in the browser's
// settings: it comes back on, and Echo (if he was waiting) says so.
async function watchMicPermission() {
  try {
    const status = await navigator.permissions.query({ name: "microphone" });
    setMicBlocked(status.state === "denied");
    status.addEventListener("change", () => {
      setMicBlocked(status.state === "denied");
      if (status.state !== "denied" && echo.message?.classList.contains("is-deaf")) {
        echoSays("Thanks, my microphone's live now. Press the mic whenever you're ready.", "ready");
      }
    });
  } catch { /* not supported: a refused start tells us instead */ }
}

function showVoiceText(interim = "") {
  const spoken = [voice.heard, interim].filter(Boolean).join(" ");
  const shown = interim ? spoken : tidyTranscript(spoken);
  chatInput.value = [voice.before, shown].filter(Boolean).join(" ");
  chatInput.scrollLeft = chatInput.scrollWidth;
  if (voice.listening && shown) {
    echo.message?.classList.remove("is-snapping");
    echoSays(`Taking it down: “${shown}…”`, "noting");
  }
}

function armSilenceTimer() {
  clearTimeout(voice.silenceTimer);
  const quiet = voice.heard ? VOICE_SILENCE_MS : VOICE_NO_SPEECH_MS;
  voice.silenceTimer = setTimeout(() => stopListening(), quiet);
}

function stopListening({ cancel = false, quiet = false } = {}) {
  if (!voice.listening) return;
  voice.listening = false;
  // Sent mid-sentence: keep the words still being recognised.
  if (!cancel && voice.interim) voice.heard = [voice.heard, voice.interim].filter(Boolean).join(" ");
  voice.interim = "";
  clearTimeout(voice.silenceTimer);
  try { voice.recognition?.stop(); } catch { /* already stopped */ }
  micButton.classList.remove("is-listening");
  micButton.setAttribute("aria-pressed", "false");
  chatInput.classList.remove("is-dictating");
  if (cancel) chatInput.value = voice.before;
  else showVoiceText();
  updateInputMeter();
  if (cancel) {
    if (!quiet) echoLeaves();
  } else if (!quiet) {
    const noted = tidyTranscript(voice.heard);
    if (noted) {
      echoSays(`Got the story: “${noted}” Check it in the box, then press Enter or Send and I'll hand it to Percy the postman.`, "noted");
    } else {
      echoSays("No story yet: I couldn't hear anything. Try again a little closer to the microphone, in English.", "missed");
    }
  }
  chatInput.focus();
}

const VOICE_ERRORS = {
  "audio-capture": "I can't find a microphone. Check that one is connected and switched on, then try again.",
  network: "I lost the connection: the browser's speech service is online, so voice input needs the internet. Please try again or type your question.",
};

function startListening({ retry = false } = {}) {
  if (voice.listening || chatInput.disabled || voice.blocked) return;
  stopSpeech(); // don't transcribe the assistant reading an answer aloud
  if (activeSpeechButton) activeSpeechButton.textContent = "▶ Listen";
  const recognition = new SpeechRecognitionApi();
  recognition.lang = voice.locale;
  recognition.interimResults = true;
  recognition.maxAlternatives = 3;
  // Safari's continuous mode is unreliable; one utterance per press there.
  recognition.continuous = !IS_SAFARI;
  voice.recognition = recognition;
  voice.listening = true;
  voice.before = chatInput.value.trim();
  voice.heard = "";
  voice.interim = "";
  voice.startedAt = Date.now();
  micButton.classList.add("is-listening");
  micButton.setAttribute("aria-pressed", "true");
  chatInput.classList.add("is-dictating");
  setVoiceHint("Listening… pause to finish, Esc to cancel.");
  if (!retry) echoArrives(); // the accent fallback keeps the same Echo
  echoSays("Echo here, reporting live! I'm listening: ask your question in English, and pause when you're done.", "listening");
  if (!retry) echoSnaps();

  // Writing starts the moment speech is heard, before the first words arrive.
  recognition.onspeechstart = () => { if (recognition === voice.recognition) echoStartsWriting(); };

  recognition.onresult = (event) => {
    if (recognition !== voice.recognition) return;
    let interim = "";
    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      const result = event.results[index];
      if (result.isFinal) voice.heard = [voice.heard, bestAlternative(result).trim()].filter(Boolean).join(" ");
      else interim += result[0].transcript;
    }
    interim = interim.trim();
    voice.interim = interim; // kept if Enter sends before these words are final
    showVoiceText(interim);
    armSilenceTimer();
  };
  recognition.onerror = async (event) => {
    if (recognition !== voice.recognition) return;
    if (event.error === "language-not-supported" && !voice.retriedLocale) {
      voice.retriedLocale = true; // this engine lacks that English: use US English
      voice.locale = "en-US";
      voice.listening = false;
      startListening({ retry: true });
      return;
    }
    if (event.error === "no-speech" || event.error === "aborted") return;
    if (event.error === "not-allowed" || event.error === "service-not-allowed") {
      // No permission: the mic is disabled until the browser allows it.
      stopListening({ cancel: true, quiet: true });
      setVoiceHint("");
      setMicBlocked(true);
      echoCantHear(event.error);
      return;
    }
    stopListening({ quiet: true });
    setVoiceHint("");
    echoSays(VOICE_ERRORS[event.error] || "Something interrupted me. Please try again, or type your question.", "missed");
  };
  recognition.onend = () => {
    if (recognition !== voice.recognition || !voice.listening) return;
    // Chrome ends a session on its own now and then: carry on while the visitor
    // is still talking, unless it has been running for over a minute.
    if (!IS_SAFARI && Date.now() - voice.startedAt < 60000) {
      try {
        recognition.start();
        return;
      } catch { /* fall through and finish */ }
    }
    stopListening();
  };
  try {
    recognition.start();
    armSilenceTimer();
  } catch {
    stopListening({ quiet: true });
    echoSays("I couldn't start listening. Please try again.", "missed");
  }
}

if (micButton && SpeechRecognitionApi && window.isSecureContext) {
  micButton.hidden = false;
  watchMicPermission();
  micButton.addEventListener("click", async () => {
    if (voice.listening) {
      stopListening();
      return;
    }
    if (voice.blocked) {
      // Still refused: Echo explains. Allowed since (or only dismissed): try again.
      if ((await micPermission()) === "denied") {
        echoCantHear();
        return;
      }
      setMicBlocked(false);
    }
    startListening();
  });
  chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && voice.listening) {
      event.preventDefault();
      stopListening({ cancel: true });
    }
  });
  // Enter sends while the microphone is live: in the box, on the mic button
  // (where focus is after pressing it), or with nothing focused.
  document.addEventListener("keydown", (event) => {
    if (!voice.listening || event.key !== "Enter" || event.isComposing || event.shiftKey) return;
    const target = event.target;
    if (target !== chatInput && target !== micButton && target !== document.body) return;
    event.preventDefault();
    chatForm.requestSubmit();
  }, true);
  // Typing takes over from the microphone.
  chatInput.addEventListener("beforeinput", () => { if (voice.listening) stopListening(); });
  // Runs before the send handler: finish listening, then Echo hands his note
  // to Percy the postman, who carries the question to the agents as usual.
  chatForm.addEventListener("submit", () => {
    stopListening();
    const question = chatInput.value.trim();
    const sending = question && !chatInput.disabled && !questionProblem(question).problem;
    if (sending && echo.message?.classList.contains("is-noted")) {
      echoSays("Story filed! I've handed my notes to Percy the postman, and he's taking them to the agents. 📮", "handed");
      echo.message = null;
    }
  }, true);
  // The box is disabled while an answer is written or the chat is offline.
  new MutationObserver(() => {
    if (chatInput.disabled) stopListening({ quiet: true });
    micButton.disabled = chatInput.disabled;
  }).observe(chatInput, { attributes: true, attributeFilter: ["disabled"] });
  micButton.disabled = chatInput.disabled;
} else if (voiceNote) {
  voiceNote.textContent = "🎤 Voice input isn't available in this browser: it understands English only and works in Chrome, Edge and Safari. Questions must be in English too.";
}

// ---- Zoom: the page and the chat text, each on its own ------------------------------
// A+ / A− / reset (the percentage) in the site header zoom the page; the same trio
// under the chat box sizes the chat text. Each click brings in the agent who does
// it: Max raises his magnifying glass to zoom in, Mini fires her shrink light to
// zoom out. Sizes are remembered on this device.
const ZOOM_LEVELS = [0.8, 0.9, 1, 1.1, 1.25, 1.4, 1.6];
const ZOOM_TARGET = { page: "--page-zoom", chat: "--chat-zoom" };
const zoomState = { page: 1, chat: 1 };

function savedZoom(scope) {
  try {
    const value = Number(localStorage.getItem(`zoom.${scope}`));
    return ZOOM_LEVELS.includes(value) ? value : 1;
  } catch {
    return 1;
  }
}

function applyZoom(scope, level) {
  zoomState[scope] = level;
  document.documentElement.style.setProperty(ZOOM_TARGET[scope], String(level));
  try { localStorage.setItem(`zoom.${scope}`, String(level)); } catch { /* private mode */ }
  const percent = `${Math.round(level * 100)}%`;
  document.querySelectorAll(`.zoom-control[data-zoom-scope="${scope}"]`).forEach((control) => {
    const label = control.querySelector('[data-zoom="reset"]');
    label.textContent = percent;
    label.setAttribute("aria-label", `${scope === "page" ? "Page zoom" : "Chat text"} ${percent}: reset to 100%`);
    control.querySelector('[data-zoom="out"]').disabled = level === ZOOM_LEVELS[0];
    control.querySelector('[data-zoom="in"]').disabled = level === ZOOM_LEVELS[ZOOM_LEVELS.length - 1];
  });
}

// The agent's cameo beside the button: his or her prop in action and one line.
let zoomCameoTimer = 0;
function zoomCameo(action, button, level, scope) {
  const zoomingIn = action === "in" || (action === "reset" && level >= 1 && zoomState[scope] < 1);
  const kind = zoomingIn ? "zoomer" : "shrinker";
  const what = scope === "page" ? "the page" : "the chat text";
  const percent = `${Math.round(level * 100)}%`;
  const line = action === "reset"
    ? `${zoomingIn ? "Max" : "Mini"}: ${what} is back to normal, 100%.`
    : zoomingIn
      ? `Max: zooming ${what} in to ${percent}!`
      : `Mini: shrinking ${what} to ${percent}!`;
  agentCameo(kind, line, button, zoomingIn ? "zoomIn" : "zoomOut");
}

function agentCameo(kind, line, button, sound) {
  document.querySelector(".zoom-cameo")?.remove();
  clearTimeout(zoomCameoTimer);
  const cameo = document.createElement("div");
  cameo.className = `zoom-cameo zoom-cameo-${kind}`;
  cameo.setAttribute("role", "status");
  const stage = document.createElement("span");
  stage.className = "zoom-cameo-figure";
  stage.append(cartoonFigure(kind));
  const bubble = document.createElement("span");
  bubble.className = "zoom-cameo-line";
  bubble.textContent = line;
  cameo.append(stage, bubble);
  document.body.append(cameo);
  // Next to the button that was pressed: below it in the header, above it by the chat box.
  const spot = button.getBoundingClientRect();
  const box = cameo.getBoundingClientRect();
  const left = Math.min(Math.max(8, spot.left + spot.width / 2 - box.width / 2), window.innerWidth - box.width - 8);
  const below = spot.bottom + 8 + box.height < window.innerHeight;
  cameo.style.left = `${Math.round(left)}px`;
  cameo.style.top = `${Math.round(below ? spot.bottom + 8 : spot.top - box.height - 8)}px`;
  playSfx(sound);
  zoomCameoTimer = setTimeout(() => {
    cameo.classList.add("is-leaving");
    setTimeout(() => cameo.remove(), 400);
  }, 2000);
}

function zoom(scope, action, button) {
  const index = ZOOM_LEVELS.indexOf(zoomState[scope]);
  let level = zoomState[scope];
  if (action === "in") level = ZOOM_LEVELS[Math.min(index + 1, ZOOM_LEVELS.length - 1)];
  else if (action === "out") level = ZOOM_LEVELS[Math.max(index - 1, 0)];
  else level = 1;
  if (level === zoomState[scope]) return;
  zoomCameo(action, button, level, scope);
  applyZoom(scope, level);
  if (scope === "chat") chatMessages.scrollTop = chatMessages.scrollHeight;
}

Object.keys(ZOOM_TARGET).forEach((scope) => applyZoom(scope, savedZoom(scope)));
document.querySelectorAll(".zoom-control").forEach((control) => {
  control.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-zoom]");
    if (button && !button.disabled) zoom(control.dataset.zoomScope, button.dataset.zoom, button);
  });
});

// ---- Font styles: Stella dresses the whole site ---------------------------------------
// Every font on the site comes from --sans, --serif and --mono, so one attribute on
// <html> restyles all of it: the page, the chat, the family, the agents' cameos.
const FONT_STYLES = [
  { id: "original", name: "Original" },
  { id: "classic", name: "Classic serif" },
  { id: "readable", name: "Easy reading" },
  { id: "friendly", name: "Friendly" },
  { id: "typewriter", name: "Typewriter" },
];
const FONT_SAMPLES = {
  original: '"DM Sans", "Segoe UI", sans-serif',
  classic: 'Georgia, "Times New Roman", serif',
  readable: 'Verdana, Tahoma, "Segoe UI", sans-serif',
  friendly: '"Comic Sans MS", "Chalkboard SE", "Comic Neue", cursive',
  typewriter: '"Courier New", Courier, monospace',
};
const fontChoices = document.querySelector("[data-font-choices]");

function savedFont() {
  try {
    const value = localStorage.getItem("font.style");
    return FONT_STYLES.some((style) => style.id === value) ? value : "original";
  } catch {
    return "original";
  }
}

function applyFont(id) {
  if (id === "original") delete document.documentElement.dataset.font;
  else document.documentElement.dataset.font = id;
  try { localStorage.setItem("font.style", id); } catch { /* private mode */ }
  document.querySelectorAll("[data-font-choice]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.fontChoice === id));
  });
  const name = FONT_STYLES.find((style) => style.id === id).name;
  document.querySelectorAll("[data-font-cycle]").forEach((button) => {
    button.setAttribute("aria-label", `Font style: ${name}. Change it`);
    button.title = `Font style: ${name} (Stella)`;
  });
}

function restyle(id, button) {
  const current = document.documentElement.dataset.font || "original";
  if (id === current) return;
  applyFont(id);
  const name = FONT_STYLES.find((style) => style.id === id).name;
  const line = id === "original"
    ? "Stella: back to the Original look, everywhere."
    : `Stella: the whole site now wears ${name}!`;
  agentCameo("stylist", line, button, "restyle");
}

if (fontChoices) {
  FONT_STYLES.forEach((style) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "font-choice";
    button.dataset.fontChoice = style.id;
    button.textContent = style.name;
    button.style.fontFamily = FONT_SAMPLES[style.id]; // each name shown in its own font
    button.addEventListener("click", () => restyle(style.id, button));
    fontChoices.append(button);
  });
}
// In the chat: Aa moves on to the next style.
document.querySelectorAll("[data-font-cycle]").forEach((button) => {
  button.addEventListener("click", () => {
    const current = document.documentElement.dataset.font || "original";
    const index = FONT_STYLES.findIndex((style) => style.id === current);
    restyle(FONT_STYLES[(index + 1) % FONT_STYLES.length].id, button);
  });
});
applyFont(savedFont());

// The header's Aa opens the text settings: page size and font style.
const textToggle = document.querySelector("#text-settings-toggle");
const textPanel = document.querySelector("#text-settings-panel");
function setTextPanel(open) {
  textPanel.hidden = !open;
  textToggle.setAttribute("aria-expanded", String(open));
}
if (textToggle && textPanel) {
  textToggle.addEventListener("click", () => setTextPanel(textPanel.hidden));
  document.addEventListener("click", (event) => {
    if (!textPanel.hidden && !event.target.closest(".text-settings")) setTextPanel(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !textPanel.hidden) {
      setTextPanel(false);
      textToggle.focus();
    }
  });
}

// The chat lives in a floating widget: a launcher button at the bottom right
// expands it (full screen on phones). Header links and suggested questions
// open it too.
const chatWidget = document.querySelector("#chat-widget");
const chatLauncher = document.querySelector("#chat-launcher");

function setChatOpen(open, { focus = true } = {}) {
  // The assistant is down for the day: the chat door is locked and the bouncer
  // says so (and shows the agent family instead).
  if (open && chatWidget.hidden && document.documentElement.classList.contains("assistant-asleep")) {
    if (typeof doorLocked === "function") doorLocked();
    return;
  }
  chatWidget.hidden = !open;
  chatLauncher.setAttribute("aria-expanded", String(open));
  chatLauncher.setAttribute("aria-label", open ? "Minimize the chat" : "Open the resume assistant chat");
  document.documentElement.classList.toggle("chat-is-open", open);
  if (typeof syncAgentDoor === "function") syncAgentDoor(open);
  if (open) {
    chatMessages.scrollTop = chatMessages.scrollHeight;
    if (focus && !chatInput.disabled) chatInput.focus();
    if (typeof startHarness === "function") startHarness();
  } else if (focus) {
    chatLauncher.focus();
  }
}

chatLauncher.addEventListener("click", () => setChatOpen(chatWidget.hidden));
document.querySelector("#chat-close").addEventListener("click", () => setChatOpen(false));
document.querySelectorAll("[data-chat-open]").forEach((trigger) => {
  trigger.addEventListener("click", (event) => {
    event.preventDefault();
    setChatOpen(true);
  });
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !chatWidget.hidden && !document.querySelector("dialog[open]")) {
    setChatOpen(false);
  }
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
  setChatOpen(true, { focus: false });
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
    trimQuestions();
  })
  .catch(() => {});

const faqMore = document.querySelector("#faq-more");
const FAQ_PREVIEW = 4;
function trimQuestions() {
  if (!faqMore) return;
  const buttons = [...faqList.querySelectorAll(".faq-button")];
  const expanded = faqMore.getAttribute("aria-expanded") === "true";
  faqMore.hidden = buttons.length <= FAQ_PREVIEW;
  buttons.forEach((button, index) => { button.hidden = !expanded && index >= FAQ_PREVIEW; });
  faqMore.querySelector(".disclosure-label").textContent = expanded
    ? "Show fewer questions"
    : `View all ${buttons.length} questions`;
  faqMore.querySelector(".disclosure-icon").textContent = expanded ? "−" : "+";
}
if (faqMore) {
  faqMore.addEventListener("click", () => {
    faqMore.setAttribute("aria-expanded", String(faqMore.getAttribute("aria-expanded") !== "true"));
    trimQuestions();
    refreshOpenSection(faqMore);
  });
  trimQuestions();
}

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
      link.title = `${item.name} · ${item.issuer} (opens the certificate)`;
      const badge = el("span", "cert-icon");
      badge.setAttribute("aria-hidden", "true");
      const icon = document.createElement("img");
      icon.src = item.icon;
      icon.alt = "";
      icon.width = 28;
      icon.height = 28;
      icon.loading = "lazy";
      icon.decoding = "async";
      icon.addEventListener("error", () => { badge.textContent = (item.issuer || item.name).charAt(0); });
      badge.append(icon);
      const text = el("span", "cert-text");
      text.append(el("strong", "", item.name), el("small", "", item.issuer));
      link.append(badge, text, el("span", "cert-arrow", "↗"));
      return link;
    }));
    const count = document.querySelector("#cert-count");
    if (count) count.textContent = `${items.length} verified credentials · open each to check it`;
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

// Sticky header: always visible so its links can be used from anywhere on the
// page; it only turns compact once the page scrolls. The back-to-top button
// shows after the visitor has scrolled past the first screen.
const siteHeader = document.querySelector(".site-header");
const backToTop = document.querySelector("#back-to-top");
if (siteHeader || backToTop) {
  let ticking = false;
  const updateOnScroll = () => {
    ticking = false;
    const y = Math.max(window.scrollY, 0);
    if (siteHeader) siteHeader.classList.toggle("is-scrolled", y > 24);
    if (backToTop) backToTop.classList.toggle("is-visible", y > window.innerHeight * 0.8);
  };
  window.addEventListener("scroll", () => {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(updateOnScroll);
    }
  }, { passive: true });
  updateOnScroll();
}
if (backToTop) {
  backToTop.addEventListener("click", (event) => {
    event.preventDefault();
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
    const home = document.querySelector(".site-header .wordmark");
    if (home) home.focus({ preventScroll: true });
  });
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

  // The Admin agent (the manager), keeps the door; a wrong username or password
  // calls Bruno the bouncer, who stays until the right ones are given.
  const loginAgents = document.querySelector("#admin-login-agents");
  const AGENT_ASKS = "Admin agent here, the family's manager. I answer to Priyojit alone: username and password, please.";
  const loginAgent = (kind, text) => {
    const wrap = el("div", `login-agent login-agent-${kind}`);
    wrap.append(cartoonFigure(kind), el("p", "login-bubble", text));
    return wrap;
  };
  const showDoorkeeper = () => {
    loginAgents.hidden = false;
    loginAgents.classList.remove("has-bouncer", "is-welcome");
    loginAgents.replaceChildren(loginAgent("manager", AGENT_ASKS));
  };
  const callBouncer = (tooMany, paused = false) => {
    const text = paused
      ? "Bruno, security. Too many wrong tries at this door lately: it stays shut for everyone for 15 minutes. Come back then."
      : tooMany
      ? "Bruno, security. That's too many wrong tries: this door stays shut for this browser session. Start a new browser session to try again."
      : "Bruno, security. That username or password is wrong. Give me the correct username and password, or I'm not going anywhere.";
    let bouncer = loginAgents.querySelector(".login-agent-bouncer");
    if (!bouncer) {
      bouncer = loginAgent("bouncer", text);
      loginAgents.append(bouncer);
      playSfx("step");
    } else {
      bouncer.querySelector(".login-bubble").textContent = text;
      bouncer.classList.remove("is-blocking");
      void bouncer.offsetWidth; // replay the block
    }
    bouncer.classList.add("is-blocking");
    loginAgents.classList.add("has-bouncer");
  };
  const welcomeAdmin = () => {
    loginAgents.querySelector(".login-agent-bouncer")?.remove();
    loginAgents.classList.remove("has-bouncer");
    loginAgents.classList.add("is-welcome");
    loginAgents.querySelector(".login-agent-manager .login-bubble").textContent =
      "Welcome back, sir! Bruno has stepped aside. Opening your office…";
    const banner = el("p", "login-welcome-banner", "🎉 Welcome back, sir! 🎉");
    banner.setAttribute("role", "status");
    loginAgents.prepend(banner);
    playSfx("step");
  };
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
    loginAgents.hidden = true;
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
      showDoorkeeper();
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
        welcomeAdmin();
        setTimeout(() => window.location.assign("/admin"), 900);
        return;
      }
      if (response.status === 401 || response.status === 429) callBouncer(response.status === 429, result.paused === true);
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

// ---- "Where are you?" nudge --------------------------------------------------
// With the chat open and no reply for a while, the assistant knocks on the
// screen, asks where you are, then dozes off. Any typing or click wakes it.
// Sounds are synthesized with Web Audio (no audio files) and can be muted.
const soundButton = document.querySelector("#chat-sound");
const chatCard = document.querySelector("#chat-widget .chat-card");
const nudge = { element: null, timers: [], stage: "" };
const sound = { enabled: localStorage.getItem("chat-sound") !== "off", context: null, output: null };

function renderSoundButton() {
  soundButton.setAttribute("aria-pressed", String(sound.enabled));
  soundButton.setAttribute(
    "aria-label",
    sound.enabled ? "Assistant sounds on (click to mute)" : "Assistant sounds off (click to unmute)",
  );
  soundButton.title = sound.enabled ? "Sounds on" : "Sounds off";
}
renderSoundButton();
soundButton.addEventListener("click", () => {
  sound.enabled = !sound.enabled;
  localStorage.setItem("chat-sound", sound.enabled ? "on" : "off");
  if (!sound.enabled) {
    stopSounds();
    stopSpeech();
  }
  renderSoundButton();
});

function audioOutput() {
  if (!sound.enabled) return null;
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return null;
  if (!sound.context) sound.context = new AudioContextClass();
  if (sound.context.state === "suspended") sound.context.resume().catch(() => {});
  if (!sound.output) {
    sound.output = sound.context.createGain();
    sound.output.gain.value = 0.55;
    sound.output.connect(sound.context.destination);
  }
  return sound.output;
}

function stopSounds() {
  if (sound.output) {
    const output = sound.output;
    sound.output = null;
    try {
      output.gain.setTargetAtTime(0, sound.context.currentTime, 0.05);
      setTimeout(() => output.disconnect(), 300);
    } catch { output.disconnect(); }
  }
}

function noiseBuffer(context, seconds) {
  const buffer = context.createBuffer(1, Math.ceil(context.sampleRate * seconds), context.sampleRate);
  const data = buffer.getChannelData(0);
  const chunk = new Uint32Array(16384); // getRandomValues fills at most 64 KB a call
  for (let start = 0; start < data.length; start += chunk.length) {
    crypto.getRandomValues(chunk);
    const end = Math.min(data.length, start + chunk.length);
    for (let i = start; i < end; i += 1) data[i] = (chunk[i - start] / 4294967295) * 2 - 1;
  }
  return buffer;
}

// One knuckle knock on wood: a short pitched thud plus a filtered click.
function playKnock(delay) {
  const output = audioOutput();
  if (!output) return;
  const context = sound.context;
  const start = context.currentTime + delay;
  const thud = context.createOscillator();
  thud.type = "sine";
  thud.frequency.setValueAtTime(190, start);
  thud.frequency.exponentialRampToValueAtTime(65, start + 0.09);
  const thudGain = context.createGain();
  thudGain.gain.setValueAtTime(0.0001, start);
  thudGain.gain.exponentialRampToValueAtTime(0.9, start + 0.004);
  thudGain.gain.exponentialRampToValueAtTime(0.0001, start + 0.14);
  thud.connect(thudGain).connect(output);
  thud.start(start);
  thud.stop(start + 0.16);
  const click = context.createBufferSource();
  click.buffer = noiseBuffer(context, 0.04);
  const band = context.createBiquadFilter();
  band.type = "bandpass";
  band.frequency.value = 1500;
  band.Q.value = 1.2;
  const clickGain = context.createGain();
  clickGain.gain.setValueAtTime(0.35, start);
  clickGain.gain.exponentialRampToValueAtTime(0.0001, start + 0.04);
  click.connect(band).connect(clickGain).connect(output);
  click.start(start);
}

function playKnockKnock() {
  [0, 0.2, 0.62, 0.82].forEach(playKnock);
}

// One snore: a low, raspy inhale that swells and fades, then a soft exhale.
function playSnore(delay) {
  const output = audioOutput();
  if (!output) return;
  const context = sound.context;
  const start = context.currentTime + delay;
  const rumble = context.createOscillator();
  rumble.type = "sawtooth";
  rumble.frequency.setValueAtTime(62, start);
  rumble.frequency.linearRampToValueAtTime(88, start + 1.1);
  const tremolo = context.createOscillator();
  tremolo.frequency.value = 28;
  const tremoloDepth = context.createGain();
  tremoloDepth.gain.value = 0.05;
  const low = context.createBiquadFilter();
  low.type = "lowpass";
  low.frequency.value = 380;
  const inhale = context.createGain();
  inhale.gain.setValueAtTime(0.0001, start);
  inhale.gain.linearRampToValueAtTime(0.16, start + 0.7);
  inhale.gain.linearRampToValueAtTime(0.0001, start + 1.3);
  tremolo.connect(tremoloDepth).connect(inhale.gain);
  rumble.connect(low).connect(inhale).connect(output);
  const breath = context.createBufferSource();
  breath.buffer = noiseBuffer(context, 1.2);
  const breathFilter = context.createBiquadFilter();
  breathFilter.type = "lowpass";
  breathFilter.frequency.value = 650;
  const exhale = context.createGain();
  exhale.gain.setValueAtTime(0.0001, start + 1.35);
  exhale.gain.linearRampToValueAtTime(0.05, start + 1.7);
  exhale.gain.linearRampToValueAtTime(0.0001, start + 2.4);
  breath.connect(breathFilter).connect(exhale).connect(output);
  rumble.start(start);
  tremolo.start(start);
  rumble.stop(start + 1.35);
  tremolo.stop(start + 1.35);
  breath.start(start + 1.3);
}

// The idle nudge, acted out: the bouncer walks in and knocks; when nobody answers
// he leaves and the agent on duty (male or female) waits patiently. (Sleeping is
// only for when the day's calls are used up: see the bedtime scene.)
function nudgeStage() {
  const stage = el("span", "nudge-stage");
  stage.setAttribute("aria-hidden", "true");
  const agent = cartoonFigure("agent");
  agent.classList.add("nudge-sleeper");
  const bouncer = cartoonFigure("bouncer");
  bouncer.classList.add("nudge-bouncer", "is-pinned");
  stage.append(agent, el("span", "nudge-ripple"), bouncer);
  return stage;
}

function clearNudgeTimers() {
  nudge.timers.forEach(clearTimeout);
  nudge.timers = [];
}

function showNudge() {
  if (nudge.element) return;
  const element = document.createElement("div");
  element.className = "chat-message agent-nudge is-knocking";
  element.setAttribute("role", "status");
  const text = document.createElement("p");
  text.className = "nudge-text";
  text.textContent = "Knock knock! Sorry to bother you, are you still there? Your agent is waiting for your next question. 🚪";
  element.append(nudgeStage(), text);
  chatMessages.append(element);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  nudge.element = element;
  nudge.stage = "knocking";

  const knock = () => {
    chatCard.classList.remove("is-knocked");
    void chatCard.offsetWidth; // restart the CSS animation
    chatCard.classList.add("is-knocked");
    playKnockKnock();
  };
  knock();
  nudge.timers.push(setTimeout(knock, 2600));
  nudge.timers.push(setTimeout(() => {
    if (!nudge.element) return;
    nudge.stage = "waiting";
    element.classList.replace("is-knocking", "is-waiting");
    const name = chatState.agentName || "your agent";
    text.textContent = `No worries, ${name} will wait right here. Please ask whenever you're ready. 🙂`;
  }, 6500));
}

function wakeNudge() {
  if (!nudge.element) return;
  clearNudgeTimers();
  stopSounds();
  const element = nudge.element;
  nudge.element = null;
  nudge.stage = "";
  element.classList.remove("is-knocking", "is-waiting");
  element.classList.add("is-awake");
  element.querySelector(".nudge-text").textContent = "Oh, you're back! 🙂 What would you like to know?";
  setTimeout(() => element.classList.add("is-leaving"), 2600);
  setTimeout(() => element.remove(), 3200);
}

function noteChatActivity() {
  chatState.lastInteraction = Date.now();
  wakeNudge();
}

["input", "keydown", "pointerdown", "focusin"].forEach((type) => {
  chatWidget.addEventListener(type, (event) => {
    if (event.target.closest && event.target.closest("#chat-sound")) return;
    noteChatActivity();
  });
});
chatLauncher.addEventListener("click", noteChatActivity);

setInterval(() => {
  if (chatWidget.hidden || chatState.busy || chatInput.disabled || nudge.element) return;
  if (document.visibilityState !== "visible") return;
  if (Date.now() - chatState.lastInteraction >= chatState.nudgeAfterMs) showNudge();
}, 5000);

// ---- Session allowance used up: a tired agent hands over to a brother --------------
// "Please start a new session, I'm too tired to work more in this one." One of ten
// brother agents (picked at random) takes the new session.
const BROTHER_AGENTS = ["Atlas", "Orion", "Nova", "Kai", "Leo", "Milo", "Rex", "Zane", "Finn", "Theo"];
const SISTER_AGENTS = ["Aria", "Maya", "Zara", "Ivy", "Nora", "Luna", "Isla", "Tara", "Mira", "Elsa"];
const sibling = () => (persona.value === "female" ? "sister" : "brother");
let tiredCard = null;

function sessionSpent() {
  return chatState.limit > 0 && chatState.used >= chatState.limit;
}

function pickBrother() {
  const names = persona.value === "female" ? SISTER_AGENTS : BROTHER_AGENTS;
  const others = names.filter((name) => name !== chatState.agentName);
  const values = new Uint32Array(1);
  crypto.getRandomValues(values);
  return others[values[0] % others.length];
}

function agentAvatar(className, label) {
  const avatar = el("span", `tired-avatar ${className}`);
  const eyes = el("span", "tired-eyes");
  eyes.append(el("i"), el("i"));
  avatar.append(el("span", "tired-monogram", label), eyes);
  return avatar;
}

function showTiredCard() {
  if (tiredCard || document.documentElement.classList.contains("assistant-asleep")) return;
  wakeNudge();
  const brother = pickBrother();
  const card = el("div", "chat-message tired-card");
  card.setAttribute("role", "status");
  const stage = el("div", "tired-stage");
  stage.setAttribute("aria-hidden", "true");
  const me = agentAvatar("is-me", (chatState.agentName || "PC").slice(0, 2).toUpperCase());
  me.append(el("span", "tired-sweat"));
  const sibling = agentAvatar("is-brother", brother.slice(0, 2).toUpperCase());
  sibling.append(el("span", "tired-tag", brother));
  stage.append(me, el("span", "tired-baton"), sibling);
  const title = el("p", "tired-title", "Phew… I'm all worn out 😮‍💨");
  const text = el(
    "p",
    "tired-text",
    `I've used all ${chatState.limit} calls for this session and I'm too tired to work more in it. ` +
      `Please start a new session — my ${sibling()} ${brother} will take it from here!`,
  );
  const button = el("button", "tired-button", `Start a new session with ${brother}`);
  button.type = "button";
  card.append(stage, title, text, button);
  chatMessages.append(card);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  tiredCard = card;
  playSfx("yawn");
  chatInput.disabled = true;
  chatInput.placeholder = "Start a new session to keep asking";
  updateInputMeter();

  button.addEventListener("click", () => {
    button.disabled = true;
    button.textContent = `Waking ${brother} up…`;
    fetch("/api/session/end?reason=new", { method: "POST" })
      .then((response) => {
        if (!response.ok) throw new Error("Could not start a new session.");
        return response.json();
      })
      .then((status) => {
        chatState.agentName = brother;
        chatState.asked = false;
        card.classList.add("is-handed-over");
        updateCallUsage({ ...status, restarted: null });
        document.querySelector("#chat-widget-title").textContent = `Resume assistant · ${brother}`;
        chatInput.disabled = false;
        chatInput.placeholder = "Ask about my experience or summarize our chat...";
        tiredCard = null;
        const hello = addMessage(
          `Hi, I'm ${brother}, Priyojit's resume assistant too. ${status.restarted_message || "Fresh session, fresh context — ask away!"}`,
          "assistant",
        );
        hello.classList.add("brother-hello");
        playSfx("tada");
        readAloud(hello, hello.querySelector(".message-content").textContent, "happy");
        updateInputMeter();
        chatInput.focus();
        noteChatActivity();
      })
      .catch((error) => {
        button.disabled = false;
        button.textContent = `Start a new session with ${brother}`;
        text.textContent = error.message;
      });
  });
}

// ---- Assistant persona: male or female look and voice (remembered) -----------------
const personaButton = document.querySelector("#chat-persona");
const persona = { value: localStorage.getItem("chat-persona") === "female" ? "female" : "male" };
const FEMALE_VOICE = /female|woman|zira|heera|neerja|swara|kalpana|veena|samantha|victoria|karen|moira|tessa|fiona|susan|hazel|aria|jenny|sonia|libby|natasha|catherine|salli|joanna|kendra|kimberly|raveena|aditi|google uk english female/i;
const MALE_VOICE = /\bmale\b|\bman\b|david|mark|ravi|prabhat|madhur|hemant|daniel|alex|fred|george|guy|ryan|thomas|rishi|james|brian|matthew|joey|justin|google uk english male/i;

// Android's Google voices are named "English (India)" etc.; their kind is only in
// the voice id ("en-in-x-end-local"). Known male and female ids:
const ANDROID_MALE_VOICE = /-x-(?:iom|iol|tpd|gbd|rjs|gbb|end|ene|aub|aud)\b/i;
const ANDROID_FEMALE_VOICE = /-x-(?:sfg|tpc|tpf|iob|iog|gba|gbc|gbg|ahp|cxx|ena|afh|aua|auc)\b/i;

function voiceKind(voice) {
  const id = `${voice.name} ${voice.voiceURI || ""}`;
  if (/female|woman/i.test(id) || ANDROID_FEMALE_VOICE.test(id)) return "female";
  if (/\bmale\b|\bman\b/i.test(id) || ANDROID_MALE_VOICE.test(id)) return "male";
  if (FEMALE_VOICE.test(voice.name)) return "female";
  if (MALE_VOICE.test(voice.name)) return "male";
  return null;
}

function isPhoneVoice(voice) {
  return /Android/i.test(navigator.userAgent) || Boolean(voice && /-x-|android/i.test(`${voice.name} ${voice.voiceURI || ""}`));
}

function personaVoice() {
  if (!("speechSynthesis" in window)) return null;
  const voices = window.speechSynthesis.getVoices().filter((voice) => /^en/i.test(voice.lang));
  if (!voices.length) return null;
  const matches = voices.filter((voice) => voiceKind(voice) === persona.value);
  // No voice of this kind: any voice not clearly of the other kind (the pitch
  // is shifted in speak()).
  const other = persona.value === "female" ? "male" : "female";
  const pool = matches.length ? matches : voices.filter((voice) => voiceKind(voice) !== other);
  const choices = pool.length ? pool : voices;
  // Best-sounding first: neural voices (Edge "Online (Natural)", Apple
  // "Premium/Enhanced", Android "-network"), then Indian English, then cloud voices.
  return choices.reduce((best, voice) => (voiceQuality(voice) > voiceQuality(best) ? voice : best), choices[0]) || null;
}

// Which pronunciation list suits this voice.
function voiceStyle(voice) {
  if (isPhoneVoice(voice)) return "phone";
  if (voice && /natural|neural|premium|enhanced/i.test(`${voice.name} ${voice.voiceURI || ""}`)) return "natural";
  return "browser";
}

function voiceQuality(voice) {
  const id = `${voice.name} ${voice.voiceURI || ""}`;
  let score = 0;
  if (/natural|neural|premium|enhanced|-network\b/i.test(id)) score += 4;
  if (/en[-_]IN/i.test(voice.lang)) score += 2;
  if (voice.localService === false || /^google\b/i.test(voice.name)) score += 1;
  return score;
}
if ("speechSynthesis" in window) window.speechSynthesis.getVoices(); // starts loading voices

function renderPersona() {
  const female = persona.value === "female";
  document.documentElement.dataset.persona = persona.value;
  personaButton.setAttribute("aria-pressed", String(female));
  const label = female ? "Switch to the male assistant" : "Switch to the female assistant";
  personaButton.setAttribute("aria-label", label);
  personaButton.title = label;
  // Every agent figure in the chat takes the new look, except the one walking away.
  document.querySelectorAll(".cartoon-agent:not(.is-pinned)").forEach((figure) => {
    figure.classList.toggle("is-female", female);
  });
}
renderPersona();

// Switching persona mid-chat: the current agent walks off and the other one walks in.
function personaHandover(from) {
  const name = pickBrother();
  const card = el("div", "chat-message persona-swap");
  card.setAttribute("role", "status");
  const stage = el("div", "swap-stage");
  stage.setAttribute("aria-hidden", "true");
  const leaving = cartoonFigure("agent");
  leaving.classList.add("is-pinned", "swap-leaving");
  leaving.classList.toggle("is-female", from === "female");
  const arriving = cartoonFigure("agent");
  arriving.classList.add("swap-arriving");
  const tag = el("span", "swap-tag", name);
  stage.append(arriving, tag, leaving);
  const note = el("p", "swap-text", `${chatState.agentName || "Your assistant"} is heading off — ${name} is taking over.`);
  card.append(stage, note);
  chatMessages.append(card);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  playSfx("walk");
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.setTimeout(() => {
    chatState.agentName = name;
    document.querySelector("#chat-widget-title").textContent = `Resume assistant · ${name}`;
    const hello = addMessage(
      `Hi, I'm ${name}, Priyojit's resume assistant too. I'll take it from here — same session, same context. What would you like to know?`,
      "assistant",
    );
    hello.classList.add("brother-hello");
    playSfx("tada");
    readAloud(hello, hello.querySelector(".message-content").textContent, "happy");
  }, reduced ? 0 : 1900);
}

personaButton.addEventListener("click", () => {
  const from = persona.value;
  persona.value = from === "female" ? "male" : "female";
  localStorage.setItem("chat-persona", persona.value);
  stopSpeech();
  renderPersona();
  if (!chatWidget.hidden && !document.documentElement.classList.contains("assistant-asleep")) {
    personaHandover(from);
  } else {
    playSfx("tada");
  }
});

// ---- Agent harness: a traffic policeman starts the engine, then directs each answer --
// Red: safety checks. Amber: engine running (searching, thinking). Green: go (answering).
const harness = document.querySelector("#agent-harness");
const harnessStatus = harness.querySelector(".harness-status");
harness.querySelector(".harness-cop").append(cartoonFigure("cop"));
let harnessStarted = false;
let harnessTimer = 0;

function setHarness(light, status) {
  harness.dataset.light = light;
  if (status) harnessStatus.textContent = status;
}

function startHarness() {
  if (harnessStarted) return Promise.resolve();
  harnessStarted = true;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduced) {
    setHarness("ready", "Engine running · ready for your questions");
    return Promise.resolve();
  }
  const wasDisabled = chatInput.disabled;
  chatInput.disabled = true;
  harness.classList.add("is-starting");
  setHarness("red", "Stop! Running the safety checks…");
  playSfx("whistle");
  return wait(1000)
    .then(() => {
      setHarness("amber", "Starting the engine…");
      playSfx("engine");
      return wait(1300);
    })
    .then(() => {
      setHarness("green", "All clear, go ahead!");
      playSfx("whistle");
      return wait(1100);
    })
    .then(() => {
      harness.classList.remove("is-starting");
      setHarness("ready", "Engine running · ready for your questions");
      chatInput.disabled = wasDisabled || !chatOffline.hidden || sessionSpent();
      updateInputMeter();
      if (!chatInput.disabled) chatInput.focus();
    });
}

// Per question: the policeman directs each stage of the answer.
function harnessForStep(stage) {
  clearTimeout(harnessTimer);
  if (stage === "guardrails") setHarness("red", "Checking your question…");
  else if (stage === "plan") setHarness("amber", "Splitting it into parts…");
  else if (stage === "search" || stage === "evidence") setHarness("amber", "Searching the resume…");
  else if (stage === "cache") setHarness("green", "Answered before: fast lane");
  else if (stage === "draft" || stage === "verify" || stage === "usage") setHarness("green", "Go! Writing the answer…");
  else setHarness("amber", "Thinking…");
}

function harnessDone(outcome) {
  clearTimeout(harnessTimer);
  if (outcome === "refused") {
    setHarness("red", "Stopped: that request isn't allowed");
    playSfx("whistle");
  } else if (outcome === "error") {
    setHarness("red", "Engine stalled, please try again");
  } else {
    setHarness("green", "Answer delivered");
  }
  harnessTimer = setTimeout(() => setHarness("ready", "Engine running · ready for your questions"), 2600);
}

// ---- Sound effects (Web Audio, no files) and reading answers aloud -----------------
// Everything respects the sound toggle in the chat header; muting also stops speech.
function tone(output, { freq, to, start = 0, length = 0.2, type = "sine", gain = 0.25, attack = 0.01 }) {
  const context = sound.context;
  const at = context.currentTime + start;
  const oscillator = context.createOscillator();
  oscillator.type = type;
  oscillator.frequency.setValueAtTime(freq, at);
  if (to) oscillator.frequency.exponentialRampToValueAtTime(to, at + length);
  const level = context.createGain();
  level.gain.setValueAtTime(0.0001, at);
  level.gain.exponentialRampToValueAtTime(gain, at + attack);
  level.gain.exponentialRampToValueAtTime(0.0001, at + length);
  oscillator.connect(level).connect(output);
  oscillator.start(at);
  oscillator.stop(at + length + 0.05);
}

function hiss(output, { start = 0, length = 0.3, from = 800, to = 3000, gain = 0.15, q = 0.8 }) {
  const context = sound.context;
  const at = context.currentTime + start;
  const source = context.createBufferSource();
  source.buffer = noiseBuffer(context, length + 0.05);
  const band = context.createBiquadFilter();
  band.type = "bandpass";
  band.Q.value = q;
  band.frequency.setValueAtTime(from, at);
  band.frequency.exponentialRampToValueAtTime(to, at + length);
  const level = context.createGain();
  level.gain.setValueAtTime(0.0001, at);
  level.gain.exponentialRampToValueAtTime(gain, at + length * 0.3);
  level.gain.exponentialRampToValueAtTime(0.0001, at + length);
  source.connect(band).connect(level).connect(output);
  source.start(at);
}

const SFX = {
  send: (o) => { tone(o, { freq: 520, to: 880, length: 0.12, gain: 0.18 }); },
  step: (o) => { tone(o, { freq: 1250, length: 0.06, type: "triangle", gain: 0.08 }); },
  // Max's magnifying glass swelling, Mini's shrink light powering down.
  zoomIn: (o) => { tone(o, { freq: 420, to: 980, length: 0.22, type: "sine", gain: 0.1 }); },
  zoomOut: (o) => { tone(o, { freq: 980, to: 360, length: 0.24, type: "sawtooth", gain: 0.05 }); },
  // Stella's brush: a quick flourish.
  restyle: (o) => { tone(o, { freq: 660, length: 0.09, type: "triangle", gain: 0.09 }); tone(o, { freq: 880, start: 0.08, length: 0.09, type: "triangle", gain: 0.09 }); tone(o, { freq: 1320, start: 0.16, length: 0.16, type: "triangle", gain: 0.08 }); },
  // Echo's camera: the shutter's quick double click.
  shutter: (o) => { tone(o, { freq: 2200, length: 0.025, type: "square", gain: 0.05 }); tone(o, { freq: 900, start: 0.06, length: 0.04, type: "square", gain: 0.05 }); },
  chin: (o) => { tone(o, { freq: 196, to: 220, length: 0.5, type: "triangle", gain: 0.12, attack: 0.08 }); },
  book: (o) => { hiss(o, { length: 0.25, from: 1800, to: 5000, gain: 0.12 }); hiss(o, { start: 0.3, length: 0.2, from: 2200, to: 5200, gain: 0.08 }); },
  walk: (o) => { [0, 0.32, 0.64, 0.96].forEach((start) => tone(o, { freq: 110, to: 60, start, length: 0.09, gain: 0.3 })); },
  sherlock: (o) => { [0, 0.07, 0.14].forEach((start, i) => tone(o, { freq: 1800 + i * 420, start, length: 0.25, type: "triangle", gain: 0.07 })); },
  idea: (o) => { tone(o, { freq: 1318, length: 0.5, gain: 0.16 }); tone(o, { freq: 1976, start: 0.06, length: 0.6, gain: 0.1 }); },
  done: (o) => { tone(o, { freq: 784, length: 0.25, type: "triangle", gain: 0.12 }); tone(o, { freq: 1047, start: 0.12, length: 0.35, type: "triangle", gain: 0.12 }); },
  gasp: (o) => { hiss(o, { length: 0.35, from: 600, to: 2400, gain: 0.18, q: 1.4 }); },
  grumble: (o) => {
    tone(o, { freq: 92, to: 70, length: 0.7, type: "sawtooth", gain: 0.12, attack: 0.05 });
    tone(o, { freq: 98, to: 74, start: 0.05, length: 0.65, type: "square", gain: 0.05, attack: 0.05 });
  },
  sorry: (o) => { [392, 370, 349, 311].forEach((freq, i) => tone(o, { freq, start: i * 0.28, length: i === 3 ? 0.7 : 0.26, type: "triangle", gain: 0.12 })); },
  notice: (o) => { tone(o, { freq: 660, length: 0.18, gain: 0.12 }); tone(o, { freq: 495, start: 0.18, length: 0.3, gain: 0.12 }); },
  yawn: (o) => { tone(o, { freq: 340, to: 150, length: 1.2, type: "triangle", gain: 0.12, attack: 0.25 }); hiss(o, { length: 1.1, from: 900, to: 400, gain: 0.05 }); },
  drag: (o) => { hiss(o, { length: 0.9, from: 300, to: 160, gain: 0.12, q: 0.6 }); },
  lullaby: (o) => { [523, 440, 392, 440, 349].forEach((freq, i) => tone(o, { freq, start: i * 0.4, length: 0.45, gain: 0.08, attack: 0.05 })); },
  whistle: (o) => {
    // A short two-blast police whistle with a pea trill.
    [0, 0.28].forEach((start) => {
      const context = sound.context;
      const at = context.currentTime + start;
      const pipe = context.createOscillator();
      pipe.type = "sine";
      pipe.frequency.setValueAtTime(2900, at);
      const trill = context.createOscillator();
      trill.frequency.value = 38;
      const depth = context.createGain();
      depth.gain.value = 140;
      trill.connect(depth).connect(pipe.frequency);
      const level = context.createGain();
      level.gain.setValueAtTime(0.0001, at);
      level.gain.exponentialRampToValueAtTime(0.12, at + 0.02);
      level.gain.setValueAtTime(0.12, at + 0.18);
      level.gain.exponentialRampToValueAtTime(0.0001, at + 0.24);
      pipe.connect(level).connect(o);
      pipe.start(at); trill.start(at);
      pipe.stop(at + 0.26); trill.stop(at + 0.26);
    });
  },
  engine: (o) => {
    // Starter crank, then the engine catches and revs.
    [0, 0.12, 0.24].forEach((start) => hiss(o, { start, length: 0.1, from: 300, to: 180, gain: 0.12, q: 0.7 }));
    const context = sound.context;
    const at = context.currentTime + 0.4;
    const motor = context.createOscillator();
    motor.type = "sawtooth";
    motor.frequency.setValueAtTime(38, at);
    motor.frequency.exponentialRampToValueAtTime(95, at + 0.45);
    motor.frequency.exponentialRampToValueAtTime(55, at + 0.9);
    const low = context.createBiquadFilter();
    low.type = "lowpass";
    low.frequency.value = 420;
    const level = context.createGain();
    level.gain.setValueAtTime(0.0001, at);
    level.gain.exponentialRampToValueAtTime(0.22, at + 0.08);
    level.gain.exponentialRampToValueAtTime(0.0001, at + 0.95);
    motor.connect(low).connect(level).connect(o);
    motor.start(at);
    motor.stop(at + 1);
  },
  tada: (o) => { [523, 659, 784, 1047].forEach((freq, i) => tone(o, { freq, start: i * 0.09, length: i === 3 ? 0.6 : 0.2, type: "triangle", gain: 0.12 })); },
};

function playSfx(name) {
  const output = audioOutput();
  if (!output || !SFX[name]) return;
  try { SFX[name](output); } catch { /* sound is a nicety; never break the chat */ }
}

// With sound on, answers are read aloud and the assistant talks while reading.
function readAloud(message, text, moodAfter) {
  if (!sound.enabled || !text || !(window.Audio || "speechSynthesis" in window)) return;
  const button = message.querySelector(".speech-button");
  if (!button) return;
  setTimeout(() => {
    if (!sound.enabled) return;
    setMood(message, moodAfter === "happy" ? "talking" : moodAfter);
    speak(text, button, () => setMood(message, moodAfter));
  }, 700);
}

document.querySelectorAll("#chat-messages > .assistant-message").forEach((message) => {
  if (message.classList.contains("has-figure")) return;
  message.classList.add("has-figure");
  message.prepend(cartoonFigure("agent"));
  setMood(message, "happy");
});

// ---- The agent family door (bottom left) --------------------------------------------
// Chat closed: the door opens on everyone who works behind the chat, lined up, each
// explaining their job in their own voice. Chat open: the door stands ajar; a knock
// gets an agent peeping out ("we're all working"), a Do Not Disturb sign on the
// handle, the door eased shut and the bouncer on guard. Assistant down for the day:
// the chat itself is a locked door with the bouncer beside it.
const agentDoor = document.querySelector("#agent-door");
const agentDoorButton = document.querySelector("#agent-door-button");
const agentDoorBubble = document.querySelector("#agent-door-bubble");
const familyDialog = document.querySelector("#agent-family-dialog");
const familyLine = document.querySelector("#agent-family-line");
const familyAllButton = document.querySelector("#agent-family-all");
const randomName = (names) => names[randomIndex(names.length)];

// Who is in the family, what they do, and how they sound.
// Tilly, the visitor counter: the total from /api/visitors (app.visitors, kept
// in PostgreSQL). One count per browser; bots are not counted.
const VISITORS_SINCE_LABEL = "12 Dec 2026";
const visitorTally = { total: null };

function tillySays() {
  const total = visitorTally.total;
  const count = typeof total === "number"
    ? `So far I've counted ${total.toLocaleString("en-IN")} visitor${total === 1 ? "" : "s"}, you included.`
    : "My clicker is still warming up, so check back with me in a moment.";
  return `Hi, I'm Tilly, the visitor counter. I stand at the door with my clicker and count each new visitor once, one browser at a time, and I never count bots. ${count} I started tracking on ${VISITORS_SINCE_LABEL}.`;
}

// The public counter: the band under the hero (with Tilly) and the footer line.
// The band counts up once, the first time the number arrives.
function showVisitorCount(total) {
  const text = total.toLocaleString("en-IN");
  document.querySelectorAll("[data-visitor-total]").forEach((node) => {
    if (node.closest("[data-visitor-band]")) return;
    node.textContent = text;
  });
  const band = document.querySelector("[data-visitor-band]");
  if (!band) return;
  const digits = band.querySelector(".counter-digits");
  if (digits) digits.textContent = String(total % 10000).padStart(4, "0");
  const label = band.querySelector(".visitor-band-count span");
  if (label) label.textContent = total === 1 ? "visitor so far" : "visitors so far";
  const number = band.querySelector("[data-visitor-total]");
  const wasHidden = band.hidden;
  band.hidden = false;
  if (!wasHidden || window.matchMedia("(prefers-reduced-motion: reduce)").matches || total < 2) {
    number.textContent = text;
    return;
  }
  const started = performance.now();
  const step = (now) => {
    const share = Math.min(1, (now - started) / 1200);
    number.textContent = Math.round(total * (1 - (1 - share) ** 3)).toLocaleString("en-IN");
    if (share < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

async function loadVisitorTally() {
  try {
    const response = await fetch("/api/visitors", { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const data = await response.json();
    if (!data.available || typeof data.total !== "number") return;
    visitorTally.total = data.total;
    showVisitorCount(data.total);
    const words = familyLine.querySelector(".family-counter .family-says");
    if (words) words.textContent = tillySays();
    const digits = familyLine.querySelector(".family-counter .counter-digits");
    if (digits) digits.textContent = String(data.total % 10000).padStart(4, "0");
  } catch { /* offline: Tilly says her clicker is warming up */ }
}

// Salaries, in tokens: the manager earns the most (100K), the resume agents who
// do the real model work come next, and the helpers are paid by responsibility.
// The same role pays the same, whoever does it. Priyojit pays everyone.
function payLine(member) {
  if (!member.pay) return "Pays everyone's salary";
  const bonus = typeof awardsHeldBy === "function"
    ? awardsHeldBy(member.id).reduce((total, award) => total + award.bonus, 0) : 0;
  return `Paid ${member.pay}K tokens${bonus ? ` + ${bonus}K award bonus` : ""}`;
}

function paySpoken(member) {
  return member.pay ? `I'm paid ${member.pay} thousand tokens.` : "And I pay everyone's salary, in tokens.";
}

function agentFamily() {
  const brother = chatState.agentName && BROTHER_AGENTS.includes(chatState.agentName) ? chatState.agentName : randomName(BROTHER_AGENTS);
  const sister = chatState.agentName && SISTER_AGENTS.includes(chatState.agentName) ? chatState.agentName : randomName(SISTER_AGENTS);
  return [
    {
      id: "head", kind: "photo", name: "Priyojit", role: "Head of the family",
      pay: 0,
      voice: { kind: "male", pitch: 1, rate: 0.95 },
      says: "Hello, I'm Priyojit, the head of this agent family. I built every one of them, and they answer from my resume. Please meet the team, and for anything personal, do reach out to me directly. Thank you for visiting!",
    },
    {
      id: "manager", kind: "manager", name: "Admin agent", role: "Manager",
      pay: 100,
      voice: { kind: "male", pitch: 0.9, rate: 0.96 },
      says: "Good day, I'm the Admin agent, the family's manager, second only to Priyojit, and the rest of the family reports to me. I work behind the admin door and answer to Priyojit alone: when he signs in I welcome him, pull up my desk and open my notes on calls, visitors, messages and the latest chats. If anyone else tries the door with the wrong password, I call Bruno the bouncer.",
    },
    {
      id: "cop", kind: "cop", name: "Officer Signal", role: "Traffic police",
      pay: 50,
      voice: { kind: "male", pitch: 0.8, rate: 1.06 },
      says: "I'm Officer Signal, the traffic police. I check every question at the gate: too long, off topic, or trying a trick, and I wave it away. Green light means it goes through.",
    },
    {
      id: "listener", kind: "listener", name: "Echo", role: "News reporter",
      pay: 30,
      voice: { kind: "male", pitch: 1.0, rate: 1.04 },
      says: "Echo here, the family's news reporter, live from the chat! Press the microphone and I'll snap a quick photo for the front page, hold my microphone out, listen carefully, in English only, and write your question down in my notebook as you speak. When you pause, I show you my note and wait: press Enter or click Send, even while you're still talking, and I hand the story to Percy the postman. I report from Chrome, Edge and Safari, and if your browser hasn't given me permission to use the microphone, I can't hear you, so I'll tell you how to allow it.",
    },
    {
      id: "postman", kind: "postman", name: "Percy", role: "Postman",
      pay: 25,
      voice: { kind: "male", pitch: 1.2, rate: 1.12 },
      says: "Hi, I'm Percy the postman. Questions wait in line, first come, first served, and I carry each one to the agents. If a letter can't be delivered, I put it in the dead letter box and tell you.",
    },
    {
      id: "brother", kind: "agent", female: false, name: brother, role: "Resume agent",
      pay: 80,
      voice: { kind: "male", pitch: 0.95, rate: 0.98 },
      says: `I'm ${brother}, one of the brother agents. I read your question, search Priyojit's resume and answer with sources. When I'm tired, one of my brothers takes over.`,
    },
    {
      id: "sister", kind: "agent", female: true, name: sister, role: "Resume agent",
      pay: 80,
      voice: { kind: "female", pitch: 1.1, rate: 0.98 },
      says: `And I'm ${sister}, one of the sister agents. Same job, same resume, different voice. If something goes wrong I'll tell you honestly, and your question won't be counted.`,
    },
    {
      id: "coder", kind: "coder", name: "Cody", role: "Coder agent",
      pay: 70,
      voice: { kind: "male", pitch: 1.05, rate: 1.08 },
      says: "Hi, I'm Cody, the coder agent. I take an approved task and its acceptance criteria and turn them into one focused code change, then hand it to the tester. Nothing ships straight from my desk.",
    },
    {
      id: "tester", kind: "tester", name: "Tessa", role: "Tester agent",
      pay: 60,
      voice: { kind: "female", pitch: 1.15, rate: 1.02 },
      says: "Hello, I'm Tessa, the tester agent. I check that every change does what it should, try the edge cases, and make sure nothing that worked before is broken. If a check fails, it goes back to Cody.",
    },
    {
      id: "certifier", kind: "certifier", name: "Vera", role: "Certificate agent",
      pay: 40,
      voice: { kind: "female", pitch: 1.05, rate: 0.98 },
      says: "Hello, I'm Vera, the certificate agent. I read the certifications in Priyojit's resume and send each new one to him for review. Only the certificates he approves appear on the site, each linking to the issuer so you can check it yourself.",
    },
    {
      id: "zoomer", kind: "zoomer", name: "Max", role: "Zoom-in agent",
      pay: 15,
      voice: { kind: "male", pitch: 1.1, rate: 1.05 },
      says: "Hi, I'm Max, the zoom-in agent, and I never go anywhere without my magnifying glass. Press A plus at the top of the page, or in the chat, and I hold it up so everything grows bigger and easier to read. Your size is remembered for next time.",
    },
    {
      id: "shrinker", kind: "shrinker", name: "Mini", role: "Zoom-out agent",
      pay: 15,
      voice: { kind: "female", pitch: 1.25, rate: 1.08 },
      says: "And I'm Mini, the zoom-out agent. Press A minus and I fire my shrink light, so more fits on your screen. Press the percentage in between and everything goes back to normal size.",
    },
    {
      id: "stylist", kind: "stylist", name: "Stella", role: "Font stylist",
      pay: 15,
      voice: { kind: "female", pitch: 1.12, rate: 1.0 },
      says: "Bonjour, I'm Stella, the font stylist. Press Aa and I dress the whole site in a new font style: the page, the chat, even this family. Choose Classic serif, Easy reading, Friendly or Typewriter, or come back to the Original. I'll remember your favourite.",
    },
    {
      id: "counter", kind: "counter", name: "Tilly", role: "Visitor counter",
      pay: 20,
      voice: { kind: "female", pitch: 1.18, rate: 1.04 },
      says: tillySays(),
    },
    {
      id: "feedback-he", kind: "feedback", female: false, name: "Felix", role: "Feedback agent",
      pay: 35,
      voice: { kind: "male", pitch: 1.0, rate: 1.02 },
      says: FELIX_SAYS,
    },
    {
      id: "feedback-she", kind: "feedback", female: true, name: "Fern", role: "Feedback agent",
      pay: 35,
      voice: { kind: "female", pitch: 1.08, rate: 1.0 },
      says: FERN_SAYS,
    },
    {
      id: "bouncer", kind: "bouncer", name: "Bruno", role: "Bouncer and security agent",
      pay: 60,
      voice: { kind: "male", pitch: 0.55, rate: 0.88 },
      says: "Hello, I'm Bruno, the bouncer and the security agent. I review permissions and risky changes, and I look after the door. When the team is busy, or the day's free calls are used up, I kindly ask visitors to wait. Thank you for understanding.",
    },
  ];
}

// A voice of the wanted kind; a different one per member where the device has several.
function familyVoice(kind, index) {
  if (!("speechSynthesis" in window)) return null;
  const voices = window.speechSynthesis.getVoices().filter((voice) => /^en/i.test(voice.lang));
  const matches = voices.filter((voice) => voiceKind(voice) === kind);
  const pool = matches.length ? matches : voices;
  if (!pool.length) return null;
  const ranked = [...pool].sort((a, b) => voiceQuality(b) - voiceQuality(a));
  return ranked[index % ranked.length];
}

let familySpeaking = 0; // bumped to cancel a running "hear them all"

function familySay(member, index, done) {
  if (!("speechSynthesis" in window)) { if (done) done(); return; }
  withVoices(() => {
    const voice = familyVoice(member.voice.kind, index);
    const utterance = new SpeechSynthesisUtterance(speechText(`${member.says} ${paySpoken(member)}`, voiceStyle(voice)));
    if (voice) utterance.voice = voice;
    // No voice of the right kind: a gentle shift toward it, kept within the
    // range where the voice still sounds natural (naturalPitch).
    const matched = voice && voiceKind(voice) === member.voice.kind;
    const pitch = matched ? member.voice.pitch : member.voice.pitch * (member.voice.kind === "female" ? 1.06 : 0.94);
    utterance.pitch = naturalPitch(pitch);
    utterance.rate = member.voice.rate;
    utterance.lang = voice?.lang || "en-IN";
    utterance.onend = done || null;
    utterance.onerror = done || null;
    window.speechSynthesis.speak(utterance);
  }, done);
}

function setSpeaking(card) {
  familyLine.querySelectorAll(".family-member").forEach((item) => item.classList.toggle("is-speaking", item === card));
}

function renderFamily() {
  const members = agentFamily();
  familyLine.replaceChildren(...members.map((member, index) => {
    const item = el("li", `family-member family-${member.id}`);
    const button = el("button", "family-card");
    button.type = "button";
    button.setAttribute("aria-label", `${member.name}, ${member.role}, ${payLine(member)}: hear what they do`);
    let figure;
    if (member.kind === "photo") {
      figure = el("img", "family-photo");
      figure.src = "/static/photo-192.jpg";
      figure.alt = "";
      figure.width = 58;
      figure.height = 58;
    } else {
      figure = cartoonFigure(member.kind);
      if (member.kind === "agent" || member.kind === "feedback") figure.classList.toggle("is-female", member.female);
      figure.classList.add("is-pinned");
    }
    const stage = el("span", "family-figure");
    stage.append(figure);
    button.append(stage, el("strong", "family-name", member.name), el("span", "family-role", member.role),
      el("span", `family-pay${member.pay ? "" : " is-payer"}`, `💰 ${payLine(member)}`));
    awardsHeldBy(member.id).forEach((award) => {
      button.append(el("span", "family-award", `🏅 ${award.label}`));
    });
    const words = el("p", "family-says", member.says);
    item.append(button, words);
    button.addEventListener("click", () => {
      familySpeaking += 1;
      stopSpeech();
      setSpeaking(item);
      familySay(member, index, () => item.classList.remove("is-speaking"));
    });
    return item;
  }));
  return members;
}

function hearThemAll() {
  const members = [...familyLine.querySelectorAll(".family-member")];
  const data = agentFamily();
  familySpeaking += 1;
  const run = familySpeaking;
  stopSpeech();
  const next = (index) => {
    if (run !== familySpeaking || !familyDialog.open || index >= members.length) {
      if (run === familySpeaking) setSpeaking(null);
      return;
    }
    setSpeaking(members[index]);
    // Keep the names already on the cards (agentFamily() picks fresh ones).
    const member = { ...data[index], says: members[index].querySelector(".family-says").textContent };
    familySay(member, index, () => setTimeout(() => next(index + 1), 350));
  };
  next(0);
}

function openFamily() {
  renderFamily();
  loadVisitorTally();
  if (typeof familyDialog.showModal === "function") familyDialog.showModal();
  else familyDialog.setAttribute("open", "");
  agentDoor.classList.add("is-open-wide");
  playSfx("step");
}

function closeFamily() {
  familySpeaking += 1;
  stopSpeech();
  setSpeaking(null);
  if (familyDialog.open) familyDialog.close();
}

familyDialog.addEventListener("close", () => {
  familySpeaking += 1;
  stopSpeech();
  agentDoor.classList.remove("is-open-wide");
});
document.querySelector("#agent-family-close").addEventListener("click", closeFamily);
familyDialog.addEventListener("click", (event) => { if (event.target === familyDialog) closeFamily(); });
familyAllButton.addEventListener("click", hearThemAll);

// A short line from the door, read in the speaker's voice.
let bubbleTimer = 0;
function doorSays(text, speaker) {
  agentDoorBubble.textContent = text;
  agentDoorBubble.hidden = false;
  agentDoorBubble.dataset.speaker = speaker;
  clearTimeout(bubbleTimer);
  bubbleTimer = setTimeout(() => { agentDoorBubble.hidden = true; }, 5200);
  const member = agentFamily().find((item) => item.id === speaker);
  if (member) {
    stopSpeech();
    familySay({ ...member, says: text }, 0);
  }
}

const doorTimers = [];
function doorLater(ms, action) { doorTimers.push(setTimeout(action, ms)); }
function clearDoorTimers() { while (doorTimers.length) clearTimeout(doorTimers.pop()); }

// Chat open: ajar. A knock gets the peep, the sign, the gentle close and the bouncer.
function peepAndGuard() {
  if (agentDoor.classList.contains("is-guarded")) {
    doorSays("Sorry, the team is busy with your chat right now. Please close the chat when you're done, and I'll gladly let you meet them.", "bouncer");
    agentDoor.classList.add("is-nudged");
    doorLater(600, () => agentDoor.classList.remove("is-nudged"));
    return;
  }
  if (agentDoor.classList.contains("is-peeking")) return;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const beat = reduced ? 0.25 : 1;
  const name = chatState.agentName || (persona.value === "female" ? "Aria" : "Atlas");
  agentDoor.classList.add("is-peeking");
  agentDoor.querySelector(".door-peeper .cartoon")?.classList.toggle("is-female", persona.value === "female");
  doorSays(`Shh… sorry, ${name} here. We're all busy working on your chat right now. Could you please not disturb us? Thank you!`, persona.value === "female" ? "sister" : "brother");
  doorLater(2600 * beat, () => {
    agentDoor.classList.remove("is-peeking");
    agentDoor.classList.add("has-dnd");
  });
  doorLater(3400 * beat, () => {
    agentDoor.classList.add("is-shut"); // eased shut (CSS transition)
    playSfx("step");
  });
  doorLater(4400 * beat, () => agentDoor.classList.add("is-guarded")); // the bouncer walks in
}

// Chat closed again: the sign comes off, the bouncer leaves, the door is free.
function syncAgentDoor(chatOpen) {
  if (!agentDoor) return;
  clearDoorTimers();
  agentDoor.classList.toggle("is-ajar", chatOpen);
  if (!chatOpen) agentDoor.classList.remove("is-peeking", "has-dnd", "is-shut", "is-guarded", "is-nudged");
  agentDoorButton.setAttribute(
    "aria-label",
    teamAsleep() ? `Agent family: the team is asleep until ${wakeTimes().ist}`
      : chatOpen ? "Agent family: knock on the door (they're working on your chat)" : "Agent family: open the door and meet the team",
  );
}

// The day's calls are used up: the team has gone to bed (the bedtime scene).
function teamAsleep() {
  return document.documentElement.classList.contains("assistant-asleep");
}

// Asleep, nobody is "busy working on your chat": a peep still playing is cancelled
// and the door settles shut with Bruno on guard.
function settleDoorAsleep() {
  if (!agentDoor) return;
  clearDoorTimers();
  agentDoor.classList.remove("is-peeking", "has-dnd");
  if (agentDoorBubble.dataset.speaker === "brother" || agentDoorBubble.dataset.speaker === "sister") {
    agentDoorBubble.hidden = true;
    stopSpeech();
  }
  if (agentDoor.classList.contains("is-ajar")) agentDoor.classList.add("is-shut", "is-guarded");
  syncDoorLabel();
}

function syncDoorLabel() {
  agentDoorButton?.setAttribute(
    "aria-label",
    teamAsleep() ? `Agent family: the team is asleep until ${wakeTimes().ist}` : "Agent family: open the door and meet the team",
  );
}

// A knock while they sleep: Bruno answers, never a peeping agent.
function doorAsleep() {
  const { ist, local } = wakeTimes();
  agentDoor.classList.add("is-shut", "is-guarded", "is-nudged");
  doorLater(600, () => agentDoor.classList.remove("is-nudged"));
  doorSays(
    `Shh… sorry, they're tired and fast asleep: their work is over for today. Please come back after ${ist}${local ? ` (${local} your time)` : ""}.`,
    "bouncer",
  );
}

// The assistant is down for the day: the chat launcher becomes a locked door.
function lockChatDoor() {
  agentDoor?.classList.add("is-locked");
  chatLauncher.classList.add("is-locked");
  chatLauncher.setAttribute("aria-label", "The chat is locked for today. Meet the agent family instead");
  const label = chatLauncher.querySelector(".chat-launcher-label");
  if (label) label.textContent = "Door locked";
}

function doorLocked() {
  const { ist, local } = wakeTimes();
  doorSays(
    `Sorry, the door is locked for today. The team is resting until ${ist}${local ? ` (${local} your time)` : ""}. Please come back then, and meanwhile, do come and meet them.`,
    "bouncer",
  );
  chatLauncher.classList.add("is-nudged");
  setTimeout(() => chatLauncher.classList.remove("is-nudged"), 600);
  setTimeout(openFamily, 1400);
}

if (agentDoor) {
  agentDoor.querySelector(".door-peeper")?.append(cartoonFigure("agent"));
  agentDoor.querySelector(".door-bouncer")?.append(cartoonFigure("bouncer"));
  const launcherBouncer = document.querySelector(".chat-launcher-bouncer");
  if (launcherBouncer) launcherBouncer.append(cartoonFigure("bouncer"));
  agentDoorButton.addEventListener("click", () => {
    if (!document.documentElement.classList.contains("chat-is-open")) openFamily();
    else if (teamAsleep()) doorAsleep();
    else peepAndGuard();
  });
  syncAgentDoor(!chatWidget.hidden);
  if (document.documentElement.classList.contains("assistant-asleep")) lockChatDoor();
}

// ---- The Agent Awards: employee of the day, week, month, quarter and year ------------
// Every night the Admin agent (the manager) names the employee of the day and pays a
// 1K-token bonus; on the last night of a week, month, quarter or year he also names
// the employee of that period. Winners take fair turns: a date-based rotation through
// the 15 agents (everyone but Priyojit and the manager), the same for every visitor.
// The show starts at 10 PM IST and gives each of tonight's awards its own minute
// (10:00 the employee of the day, 10:01 the week's on a Sunday, and so on); once the
// last award's minute is over, the Admin agent says sorry, you missed today's awards.
const SHOW_START_MINUTE = 22 * 60; // 10:00 PM IST, in minutes after midnight
const AWARD_STRIDE = 7; // coprime with 15: every agent gets a turn in each cycle
// Bonus in thousands of tokens, growing with the award: 1K a day, 5K a week, and so on.
const AWARD_PERIODS = [
  { id: "day", label: "Employee of the day", offset: 0, bonus: 1 },
  { id: "week", label: "Employee of the week", offset: 3, bonus: 5 },
  { id: "month", label: "Employee of the month", offset: 6, bonus: 20 },
  { id: "quarter", label: "Employee of the quarter", offset: 9, bonus: 50 },
  { id: "year", label: "Employee of the year", offset: 12, bonus: 100 },
];
const AWARD_REASONS = {
  cop: "keeping every question safe at the gate",
  listener: "writing down every spoken question, word for word",
  postman: "delivering every question on time",
  brother: "answering visitors from Priyojit's resume, with sources",
  sister: "answering visitors from Priyojit's resume, with sources",
  coder: "building and fixing the site",
  tester: "catching bugs before any visitor did",
  certifier: "keeping every certificate in order",
  zoomer: "making the small print easy to read",
  shrinker: "fitting everything back on the screen",
  stylist: "keeping every page easy on the eyes",
  counter: "counting every single visitor",
  "feedback-he": "listening to every thumbs up and thumbs down",
  "feedback-she": "listening to every thumbs up and thumbs down",
  bouncer: "guarding the door, always politely",
};

// IST clock: a Date shifted by +5:30, read with the getUTC* methods.
function istClock(now = Date.now()) {
  const shifted = new Date(now + 330 * 60000);
  const year = shifted.getUTCFullYear();
  const month = shifted.getUTCMonth();
  const date = shifted.getUTCDate();
  const tomorrow = new Date(Date.UTC(year, month, date + 1));
  return {
    year,
    month,
    date,
    weekday: shifted.getUTCDay(), // 0 = Sunday
    dayIndex: Math.floor(shifted.getTime() / 86400000),
    minute: shifted.getUTCHours() * 60 + shifted.getUTCMinutes(),
    lastOfMonth: tomorrow.getUTCMonth() !== month,
  };
}

function periodIndex(periodId, clock) {
  if (periodId === "day") return clock.dayIndex;
  if (periodId === "week") return Math.floor((clock.dayIndex + 3) / 7); // weeks start on Monday
  if (periodId === "month") return clock.year * 12 + clock.month;
  if (periodId === "quarter") return clock.year * 4 + Math.floor(clock.month / 3);
  return clock.year;
}

// Is tonight the last night of this period (so its award is presented tonight)?
function presentedTonight(periodId, clock) {
  if (periodId === "day") return true;
  if (periodId === "week") return clock.weekday === 0;
  if (periodId === "month") return clock.lastOfMonth;
  if (periodId === "quarter") return clock.lastOfMonth && clock.month % 3 === 2;
  return clock.lastOfMonth && clock.month === 11;
}

// Tonight's awards in presentation order: one minute each from 10 PM IST.
function tonightsPeriods(clock) {
  return AWARD_PERIODS.filter((period) => presentedTonight(period.id, clock));
}

function showPhase(clock) {
  if (clock.minute < SHOW_START_MINUTE) return "before";
  if (clock.minute < SHOW_START_MINUTE + tonightsPeriods(clock).length) return "live";
  return "after";
}

// Live: which of tonight's awards is on stage this minute (0, 1, ...); else -1.
function liveSlot(clock) {
  return showPhase(clock) === "live" ? clock.minute - SHOW_START_MINUTE : -1;
}

function awardNominees() {
  return agentFamily().filter((member) => member.id !== "head" && member.id !== "manager");
}

// The holder of each award right now, and which ones tonight's show presents.
// Tonight's awards only (day-specific): the day's every night, plus the week's on
// Sundays, the month's on its last day, the quarter's on 31 Mar, 30 Jun, 30 Sep and
// 31 Dec, and the year's on 31 Dec. Each winner is fixed for the day and revealed
// in its own minute of the show.
function currentAwards(now = Date.now()) {
  const clock = istClock(now);
  const nominees = awardNominees();
  const order = tonightsPeriods(clock);
  // Settled from the biggest award down: an agent already winning a bigger one
  // tonight is skipped, so no one takes two awards on the same night.
  const held = new Set();
  const awards = [...order].reverse().map((period) => {
    const minute = order.indexOf(period);
    let slot = ((periodIndex(period.id, clock) * AWARD_STRIDE + period.offset) % nominees.length + nominees.length) % nominees.length;
    while (held.has(nominees[slot].id)) slot = (slot + 1) % nominees.length;
    held.add(nominees[slot].id);
    return { ...period, winner: nominees[slot], tonight: true, minute, given: clock.minute >= SHOW_START_MINUTE + minute };
  });
  return awards.reverse();
}

// Badges and bonuses: tonight's winners, once their award has been presented.
function awardsHeldBy(memberId, awards = currentAwards()) {
  return awards.filter((award) => award.given && award.winner.id === memberId);
}

function nextShowTimes(now = Date.now()) {
  const clock = istClock(now);
  const daysAhead = clock.minute < SHOW_START_MINUTE ? 0 : 1;
  const start = new Date(Date.UTC(clock.year, clock.month, clock.date + daysAhead, 16, 30)); // 10 PM IST
  const local = visitorIsInIndia ? "" : formatLocalReset(start.toISOString());
  return { start, local, when: daysAhead ? "tomorrow" : "tonight" };
}

// "Today's awards: the employee of the day at 10:00 PM IST and the employee of the
// week at 10:01 PM IST." The Admin agent says it in the advert and opening the show.
function todaysAwardsLine(clock) {
  const parts = tonightsPeriods(clock).map((period, minute) => `the ${period.label.toLowerCase()} at 10:0${minute} PM IST`);
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
  return `Today's awards: ${list}.`;
}

function awardWinnerLine(award) {
  const member = award.winner;
  return `${member.name}, the ${member.role.toLowerCase()}, for ${AWARD_REASONS[member.id] || "outstanding work"}`;
}

const ADMIN_MISSED_LINE = "Sorry, you missed today's awards. Please do visit tomorrow at 10 PM IST!";

function awardsAdvert(now = Date.now()) {
  const clock = istClock(now);
  const phase = showPhase(clock);
  const { local, when } = nextShowTimes(now);
  const localNote = local ? ` (${local} your time)` : "";
  if (phase === "live") {
    const onStage = tonightsPeriods(clock)[liveSlot(clock)];
    const left = tonightsPeriods(clock).length - liveSlot(clock);
    return `We're live! Presenting the ${onStage.label.toLowerCase()} right now, ` +
      `${left > 1 ? `${left} awards to go, one a minute` : "the last award of the night"}. ` +
      `Priyojit sir has helped us organise this, so we are doing it. ${todaysAwardsLine(clock)} Come and watch!`;
  }
  if (phase === "after") {
    return `${ADMIN_MISSED_LINE.replace("tomorrow at 10 PM IST", `tomorrow at 10 PM IST${localNote}`)} ` +
      "Tonight's winners are on the board below.";
  }
  return "Every night I name the employee of the day, with a 1K-token bonus, and on the last night of " +
    "each week, month, quarter and year, the employee of that period too (5K, 20K, 50K and 100K tokens). " +
    "Priyojit sir has helped us " +
    `organise this, so we are doing it. Please come ${when} at 10 PM IST${localNote} for the full show, ` +
    `one award a minute! ${todaysAwardsLine(clock)}`;
}

const awardsSign = document.querySelector("#awards-sign");
const awardsAdvertText = document.querySelector("#awards-advert");
const awardsBoard = document.querySelector("#awards-board");
const awardsWatch = document.querySelector("#awards-watch");
const awardsShow = document.querySelector("#awards-show");
const showStage = document.querySelector("#show-stage");
const showCaption = document.querySelector("#show-caption");
let lastShowPhase = "";

function renderAwards() {
  const now = Date.now();
  const phase = showPhase(istClock(now));
  if (awardsSign) {
    awardsSign.textContent = phase === "live" ? "🎬 Agent Awards: live now!"
      : phase === "after" ? "🏆 Agent Awards · tomorrow 10 PM IST" : "🏆 Agent Awards · 10 PM IST";
    awardsSign.classList.toggle("is-live", phase === "live");
  }
  if (!awardsBoard) return;
  awardsAdvertText.replaceChildren(el("b", "", "Admin agent: "), document.createTextNode(awardsAdvert(now)));
  awardsWatch.hidden = phase !== "live";
  awardsBoard.replaceChildren(...currentAwards(now).map((award) => {
    const item = el("li", `awards-item awards-${award.id}${award.given ? "" : " is-secret"}`);
    const figure = el("span", "awards-figure");
    if (award.given) {
      const cartoon = cartoonFigure(award.winner.kind);
      if (award.winner.kind === "agent" || award.winner.kind === "feedback") cartoon.classList.toggle("is-female", award.winner.female);
      cartoon.classList.add("is-pinned");
      figure.append(cartoon);
    } else {
      figure.append(el("span", "awards-mystery", "?"));
    }
    const text = el("span", "awards-text");
    text.append(el("strong", "", `${award.label} · +${award.bonus}K tokens`));
    if (award.given) text.append(el("span", "", awardWinnerLine(award)));
    else text.append(el("em", "awards-next", `Winner revealed tonight at 10:0${award.minute} PM IST`));
    item.append(figure, text);
    return item;
  }));
}

// The show: the Admin agent hosts, and each minute one winner steps up to the podium
// for a trophy and the bonus. Captions are read in the manager's voice when sound is
// on. Opened mid-show, it starts with the award of the current minute.
let showRun = 0;
let showSlotPlayed = -1;

function showSegment(slot, now = Date.now()) {
  const clock = istClock(now);
  const order = tonightsPeriods(clock);
  const award = currentAwards(now).find((item) => item.id === order[slot]?.id);
  if (!award) return [];
  const lines = slot === 0
    ? [{ text: "Good evening, everyone, and welcome to the Agent Awards! Priyojit sir has helped us organise this, so we are doing it." },
      { text: todaysAwardsLine(clock) }]
    : [{ text: "Welcome back to the Agent Awards! On to the next award." }];
  lines.push({ text: `And the ${award.label.toLowerCase()} is…`, drumroll: true });
  lines.push({ text: `${awardWinnerLine(award)}! Here's your trophy and a ${award.bonus}K-token bonus.`, winner: award.winner, bonus: award.bonus });
  lines.push(slot === order.length - 1
    ? { text: "That's all for tonight! Congratulations to every winner, and thank you all for a great day of work. See you tomorrow at 10 PM IST!" }
    : { text: `Stay with us: the ${order[slot + 1].label.toLowerCase()} is next, at 10:0${slot + 1} PM IST.` });
  return lines;
}

function stageWinner(member) {
  const slot = showStage.querySelector(".show-winner");
  if (!member) { slot.replaceChildren(); showStage.classList.remove("has-winner"); return; }
  const cartoon = cartoonFigure(member.kind);
  if (member.kind === "agent" || member.kind === "feedback") cartoon.classList.toggle("is-female", member.female);
  cartoon.classList.add("is-pinned");
  slot.replaceChildren(cartoon);
  showStage.classList.remove("has-winner");
  void showStage.offsetWidth; // restart the walk-in and confetti
  showStage.classList.add("has-winner");
}

function playShowSlot(slot) {
  showRun += 1;
  const run = showRun;
  showSlotPlayed = slot;
  const lines = showSegment(slot);
  const manager = agentFamily().find((member) => member.id === "manager");
  stageWinner(null);
  const step = (index) => {
    if (run !== showRun || !awardsShow.open || index >= lines.length) return;
    const line = lines[index];
    showCaption.replaceChildren(el("b", "", "Admin agent: "), document.createTextNode(line.text));
    showStage.classList.toggle("is-drumroll", Boolean(line.drumroll));
    if (line.winner) {
      showStage.querySelector(".show-bonus").textContent = `+${line.bonus}K tokens`;
      stageWinner(line.winner);
    }
    if (line.drumroll) playSfx("drag");
    // Next line when the speech ends, or after a reading-time fallback: some
    // browsers never report the end of speech, and the show must not stall.
    let advanced = false;
    const advance = (pause) => {
      if (advanced) return;
      advanced = true;
      setTimeout(() => step(index + 1), pause);
    };
    const readingTime = Math.max(line.winner ? 4200 : 3000, line.text.length * 70);
    if (sound.enabled && manager) {
      stopSpeech();
      familySay({ ...manager, says: line.text }, 1, () => advance(line.drumroll ? 900 : 1400));
      setTimeout(() => advance(0), readingTime + 4000);
    } else {
      setTimeout(() => advance(0), readingTime);
    }
  };
  step(0);
}

function playAwardsShow() {
  if (!awardsShow) return;
  const slot = liveSlot(istClock());
  if (slot < 0) { openAwards(); return; }
  const host = showStage.querySelector(".show-host");
  if (!host.firstChild) host.append(cartoonFigure("manager"));
  if (typeof awardsShow.showModal === "function") awardsShow.showModal();
  else awardsShow.setAttribute("open", "");
  playShowSlot(slot);
}

function closeAwardsShow() {
  showRun += 1;
  stopSpeech();
  if (awardsShow?.open) awardsShow.close();
}

function openAwards() {
  const phase = showPhase(istClock());
  if (phase === "live") { playAwardsShow(); return; }
  openFamily();
  document.querySelector("#agent-awards")?.scrollIntoView({ block: "start" });
  if (phase === "after") doorSays(ADMIN_MISSED_LINE, "manager");
}

awardsSign?.addEventListener("click", openAwards);
awardsWatch?.addEventListener("click", playAwardsShow);
document.querySelector("#awards-show-close")?.addEventListener("click", closeAwardsShow);
awardsShow?.addEventListener("close", () => { showRun += 1; stopSpeech(); });
awardsShow?.addEventListener("click", (event) => { if (event.target === awardsShow) closeAwardsShow(); });
document.querySelector(".awards-host-figure")?.append(cartoonFigure("manager"));

// ---- Special days: festivals and world days, plus Priyojit's family days ----
// All day (IST) a banner carries the family's wishes to everyone around the world;
// at 12:00 AM IST, or the first visit that day, confetti falls and the Admin agent
// says it at the door. Fixed dates are keyed "month-date"; Easter, Mother's Day,
// Father's Day, Friendship Day, Programmers' Day and Thanksgiving are worked out;
// festivals that follow the moon move every year, so they come from a checked
// table (the dates observed in India, from timeanddate.com; extend it as years
// pass). Priyojit's own family days are in FAMILY_DAYS.
const WORLD_DAYS = {
  "1-1": ["🎆", "Happy New Year"],
  "1-12": ["🌟", "Happy National Youth Day"],
  "1-23": ["🇮🇳", "Happy Netaji Subhas Chandra Bose Jayanti"],
  "1-26": ["🇮🇳", "Happy Indian Republic Day"],
  "2-14": ["💝", "Happy Valentine's Day"],
  "2-28": ["🔬", "Happy National Science Day"],
  "3-8": ["💐", "Happy International Women's Day"],
  "3-14": ["🥧", "Happy Pi Day"],
  "4-7": ["🩺", "Happy World Health Day"],
  "4-22": ["🌍", "Happy Earth Day"],
  "4-23": ["📚", "Happy World Book Day"],
  "5-1": ["🛠️", "Happy International Workers' Day"],
  "6-5": ["🌱", "Happy World Environment Day"],
  "6-21": ["🧘", "Happy International Day of Yoga"],
  "8-15": ["🇮🇳", "Happy Indian Independence Day"],
  "9-5": ["🍎", "Happy Teachers' Day"],
  "9-15": ["🛠️", "Happy Engineers' Day"],
  "9-21": ["🕊️", "Happy International Day of Peace"],
  "10-2": ["🕊️", "Happy Gandhi Jayanti and International Day of Non-Violence"],
  "10-5": ["🍎", "Happy World Teachers' Day"],
  "10-31": ["🎃", "Happy Halloween"],
  "11-19": ["👨", "Happy International Men's Day"],
  "11-20": ["🧒", "Happy World Children's Day"],
  "12-10": ["⚖️", "Happy Human Rights Day"],
  "12-25": ["🎄", "Merry Christmas"],
  "12-31": ["🥂", "Happy New Year's Eve"],
};

const MOON_FESTIVALS = {
  "2027-1-14": ["🪁", "Happy Makar Sankranti"], "2028-1-15": ["🪁", "Happy Makar Sankranti and Pongal"],
  "2029-1-14": ["🪁", "Happy Makar Sankranti and Pongal"], "2030-1-14": ["🪁", "Happy Makar Sankranti and Pongal"],
  "2027-1-15": ["🍚", "Happy Pongal"],
  "2027-2-6": ["🧧", "Happy Lunar New Year"], "2028-1-26": ["🧧", "Happy Lunar New Year"],
  "2029-2-13": ["🧧", "Happy Lunar New Year"], "2030-2-3": ["🧧", "Happy Lunar New Year"],
  "2027-2-11": ["🌼", "Happy Vasant Panchami and Saraswati Puja"], "2028-1-31": ["🌼", "Happy Vasant Panchami and Saraswati Puja"],
  "2029-1-19": ["🌼", "Happy Vasant Panchami and Saraswati Puja"], "2030-2-7": ["🌼", "Happy Vasant Panchami and Saraswati Puja"],
  "2027-3-6": ["🔱", "Happy Maha Shivaratri"], "2028-2-23": ["🔱", "Happy Maha Shivaratri"],
  "2029-2-11": ["🔱", "Happy Maha Shivaratri"], "2030-3-2": ["🔱", "Happy Maha Shivaratri"],
  "2027-3-22": ["🎨", "Happy Holi"], "2028-3-11": ["🎨", "Happy Holi"],
  "2029-3-1": ["🎨", "Happy Holi"], "2030-3-20": ["🎨", "Happy Holi"],
  "2027-3-10": ["🌙", "Eid al-Fitr Mubarak"], "2028-2-27": ["🌙", "Eid al-Fitr Mubarak"],
  "2029-2-15": ["🌙", "Eid al-Fitr Mubarak"], "2030-2-5": ["🌙", "Eid al-Fitr Mubarak"],
  "2027-4-7": ["🌸", "Happy Ugadi and Gudi Padwa"], "2028-3-27": ["🌸", "Happy Ugadi and Gudi Padwa"],
  "2029-4-14": ["🌸", "Happy Ugadi and Gudi Padwa"], "2030-4-3": ["🌸", "Happy Ugadi and Gudi Padwa"],
  "2027-4-15": ["🚩", "Happy Ram Navami"], "2028-4-3": ["🚩", "Happy Ram Navami"],
  "2029-4-22": ["🚩", "Happy Ram Navami"], "2030-4-12": ["🚩", "Happy Ram Navami"],
  "2027-4-19": ["🙏", "Happy Mahavir Jayanti"], "2028-4-7": ["🙏", "Happy Mahavir Jayanti"],
  "2029-4-26": ["🙏", "Happy Mahavir Jayanti"], "2030-4-16": ["🙏", "Happy Mahavir Jayanti"],
  "2027-5-17": ["🐑", "Eid al-Adha Mubarak"], "2028-5-6": ["🐑", "Eid al-Adha Mubarak"],
  "2029-4-25": ["🐑", "Eid al-Adha Mubarak"], "2030-4-14": ["🐑", "Eid al-Adha Mubarak"],
  "2027-7-5": ["🛕", "Happy Rath Yatra"], "2028-6-24": ["🛕", "Happy Rath Yatra"],
  "2029-7-13": ["🛕", "Happy Rath Yatra"], "2030-7-2": ["🛕", "Happy Rath Yatra"],
  "2027-8-17": ["🪢", "Happy Raksha Bandhan"], "2028-8-5": ["🪢", "Happy Raksha Bandhan"],
  "2029-8-23": ["🪢", "Happy Raksha Bandhan"], "2030-8-13": ["🪢", "Happy Raksha Bandhan"],
  "2027-8-25": ["🦚", "Happy Janmashtami"], "2028-8-13": ["🦚", "Happy Janmashtami"],
  "2029-9-1": ["🦚", "Happy Janmashtami"], "2030-8-21": ["🦚", "Happy Janmashtami"],
  "2027-9-4": ["🐘", "Happy Ganesh Chaturthi"], "2028-8-23": ["🐘", "Happy Ganesh Chaturthi"],
  "2029-9-11": ["🐘", "Happy Ganesh Chaturthi"], "2030-9-1": ["🐘", "Happy Ganesh Chaturthi"],
  "2027-9-12": ["🌺", "Happy Onam"], "2028-9-1": ["🌺", "Happy Onam"],
  "2029-8-22": ["🌺", "Happy Onam"], "2030-9-9": ["🌺", "Happy Onam"],
  "2027-10-9": ["🏹", "Happy Durga Puja and Dussehra"], "2028-9-27": ["🏹", "Happy Durga Puja and Dussehra"],
  "2029-10-16": ["🏹", "Happy Durga Puja and Dussehra"], "2030-10-6": ["🏹", "Happy Durga Puja and Dussehra"],
  "2027-10-29": ["🪔", "Happy Diwali"], "2028-10-17": ["🪔", "Happy Diwali"],
  "2029-11-5": ["🪔", "Happy Diwali"], "2030-10-26": ["🪔", "Happy Diwali"],
  "2027-11-4": ["☀️", "Happy Chhath Puja"], "2028-10-23": ["☀️", "Happy Chhath Puja"],
  "2029-11-11": ["☀️", "Happy Chhath Puja"], "2030-11-1": ["☀️", "Happy Chhath Puja"],
  "2027-12-25": ["🕎", "Happy Hanukkah"], "2028-12-13": ["🕎", "Happy Hanukkah"],
  "2029-12-2": ["🕎", "Happy Hanukkah"], "2030-12-21": ["🕎", "Happy Hanukkah"],
};

function easterSunday(year) { // [month, date], month counted from 0 (Gregorian computus)
  const a = year % 19, b = Math.floor(year / 100), c = year % 100;
  const d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  const n = h + l - 7 * m + 114;
  return [Math.floor(n / 31) - 1, (n % 31) + 1];
}

function worldOccasions(clock) {
  const found = [];
  const fixed = WORLD_DAYS[`${clock.month + 1}-${clock.date}`];
  if (fixed) found.push(fixed[0] === "🎆" ? ["🎆", `Happy New Year ${clock.year}`] : fixed);
  const [easterMonth, easterDate] = easterSunday(clock.year);
  if (clock.month === easterMonth && clock.date === easterDate) found.push(["🐣", "Happy Easter"]);
  const nth = (month, weekday, first) => clock.month === month && clock.weekday === weekday
    && clock.date >= first && clock.date < first + 7;
  if (nth(4, 0, 8)) found.push(["💐", "Happy Mother's Day"]);
  if (nth(5, 0, 15)) found.push(["👔", "Happy Father's Day"]);
  if (nth(7, 0, 1)) found.push(["🤝", "Happy Friendship Day"]); // first Sunday of August, as in India
  // The 256th day of the year: 13 September, or 12 September in a leap year.
  const leap = (clock.year % 4 === 0 && clock.year % 100 !== 0) || clock.year % 400 === 0;
  if (clock.month === 8 && clock.date === (leap ? 12 : 13)) found.push(["💻", "Happy Programmers' Day"]);
  if (nth(10, 4, 22)) found.push(["🦃", "Happy Thanksgiving"]);
  const moon = MOON_FESTIVALS[`${clock.year}-${clock.month + 1}-${clock.date}`];
  if (moon) found.push(moon);
  return found;
}

function joinWishes(wishes) {
  return wishes.length < 2 ? wishes.join("") : `${wishes.slice(0, -1).join(", ")} and ${wishes.at(-1)}`;
}

// Priyojit's own family days, keyed "month-date": [banner, what the Admin agent says].
const FAMILY_DAYS = {
  "2-17": ["🎂 Happy birthday to Priyojit sir's father! Many happy returns of the day.",
    "Happy birthday to Priyojit sir's father! Wishing him good health and a wonderful year ahead."],
  "3-2": ["🎂 Happy birthday, Priyojit sir! Many happy returns of the day.",
    "Happy birthday, Priyojit sir! Thank you for building us. Many happy returns of the day!"],
  "3-26": ["🎂 Happy birthday to Priyojit sir's mother! Many happy returns of the day.",
    "Happy birthday to Priyojit sir's mother! Wishing her good health and a wonderful year ahead."],
  "4-9": ["🎂 Happy birthday to Priyojit sir's wife! Many happy returns of the day.",
    "Happy birthday to Priyojit sir's wife! Wishing her a joyful year ahead."],
  "4-21": ["💍 Happy wedding anniversary, Priyojit sir and ma'am! Wishing you many more happy years together.",
    "Happy wedding anniversary, Priyojit sir and ma'am! Wishing you many more happy years together!"],
};

function specialDay(clock) {
  const occasions = worldOccasions(clock);
  const family = FAMILY_DAYS[`${clock.month + 1}-${clock.date}`];
  if (!family && !occasions.length) return null;
  const banner = [];
  const line = [];
  if (family) {
    banner.push(family[0]);
    line.push(family[1]);
  }
  if (occasions.length) {
    banner.push(`${joinWishes(occasions.map(([emoji, wish]) => `${emoji} ${wish}`))} to everyone around the world!`);
    line.push(`${joinWishes(occasions.map(([, wish]) => wish))} to everyone around the world!`);
  }
  return {
    id: `${clock.year}-${clock.month + 1}-${clock.date}`,
    names: occasions.map(([, wish]) => wish),
    banner: `${banner.join(" ")} From all of us in the agent family.`,
    line: `${line.join(" ")} From all of us in the agent family.`,
  };
}

const celebrationBanner = document.querySelector("#celebration-banner");
const celebrationConfetti = document.querySelector("#celebration-confetti");
let lastSpecialId = "";

function celebrate(day, announce) {
  if (!celebrationBanner) return;
  celebrationBanner.querySelector(".celebration-text").textContent = day.banner;
  celebrationBanner.hidden = false;
  if (!announce) return;
  let seen = "";
  try { seen = sessionStorage.getItem("celebrated") || ""; } catch { /* storage blocked */ }
  if (seen === day.id) return;
  try { sessionStorage.setItem("celebrated", day.id); } catch { /* storage blocked */ }
  celebrationConfetti.classList.remove("is-falling");
  void celebrationConfetti.offsetWidth;
  celebrationConfetti.classList.add("is-falling");
  setTimeout(() => doorSays(day.line, "manager"), 600);
}

function syncSpecialDay() {
  const day = specialDay(istClock());
  const id = day ? day.id : "";
  if (id === lastSpecialId) return;
  lastSpecialId = id;
  if (day) celebrate(day, true);
  else if (celebrationBanner) celebrationBanner.hidden = true;
}

document.querySelector("#celebration-close")?.addEventListener("click", () => { celebrationBanner.hidden = true; });

// Keep the sign and the board in step with the clock; at 10 PM IST the Admin agent
// announces the show from the door, and at 10:01 PM IST the show is over.
function tickAwards() {
  syncSpecialDay(); // midnight IST: a festival, a world day or a family day
  const clock = istClock();
  const phase = showPhase(clock);
  // A new minute of the show: the next award comes on stage.
  const slot = liveSlot(clock);
  if (awardsShow?.open && slot >= 0 && slot !== showSlotPlayed) playShowSlot(slot);
  if (awardsShow?.open && phase === "after" && showSlotPlayed >= 0) showSlotPlayed = -1; // let the last award finish
  if (phase !== lastShowPhase || slot >= 0) {
    if (lastShowPhase === "before" && phase === "live") {
      doorSays("The Agent Awards are starting now! Tap the 🎬 sign to watch the show.", "manager");
    }
    if (lastShowPhase === "live" && phase === "after" && familyDialog.open) doorSays(ADMIN_MISSED_LINE, "manager");
    lastShowPhase = phase;
    renderAwards();
    if (familyDialog.open) renderFamily();
  }
}
renderAwards();
syncSpecialDay();
lastShowPhase = showPhase(istClock());
setInterval(tickAwards, 5000);

// ---- Agent team scenes: the coder at the laptop, the tester checking, Bruno on guard --
document.querySelectorAll("[data-agent-figure]").forEach((slot) => {
  slot.append(cartoonFigure(slot.dataset.agentFigure));
});

// ---- Collapsible sections ------------------------------------------------------------
// Each section shows its heading and a peek of its content, and opens by itself when it
// scrolls into view, or with the arrow. Hovering highlights it. Without JavaScript
// everything stays open. A section the visitor closed stays closed until they open it.
const collapsibleSections = [...document.querySelectorAll("[data-collapsible]")];
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

function sectionTitle(section) {
  const heading = section.querySelector("h2");
  return heading ? heading.innerText.replace(/\s+/g, " ").trim() : "this section";
}

function peekHeight(section) {
  const heading = section.querySelector("h2");
  if (!heading) return 220;
  const top = section.getBoundingClientRect().top;
  return Math.max(160, Math.round(heading.getBoundingClientRect().bottom - top + 70));
}

function setSectionOpen(section, open, { instant = false } = {}) {
  const toggle = section.querySelector(":scope > .section-toggle");
  section.classList.toggle("is-collapsed", !open);
  if (toggle) {
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", `${open ? "Collapse" : "Expand"} the section: ${sectionTitle(section)}`);
  }
  const full = section.scrollHeight;
  const peek = peekHeight(section);
  const finish = () => { if (!section.classList.contains("is-collapsed")) section.style.maxHeight = "none"; };
  if (instant || reduceMotion.matches) {
    section.style.maxHeight = open ? "none" : `${peek}px`;
    return;
  }
  // Animate between fixed heights, then let an open section grow freely again.
  section.style.maxHeight = `${open ? peek : full}px`;
  requestAnimationFrame(() => {
    section.style.maxHeight = `${open ? full : peek}px`;
  });
  section.addEventListener("transitionend", finish, { once: true });
}

// Content inside an open section changed size (for example "View all"): keep it open.
function refreshOpenSection(node) {
  const section = node.closest("[data-collapsible]");
  if (section && !section.classList.contains("is-collapsed")) section.style.maxHeight = "none";
}

// A jump (menu link, #hash) opens the target's section and every section above it
// first, so nothing above can open later and push the target down.
function openSectionFor(target) {
  const section = target && target.closest("[data-collapsible]");
  if (!section) return;
  for (const item of collapsibleSections) {
    if (item.classList.contains("is-collapsed") && item.dataset.userToggled !== "true") {
      setSectionOpen(item, true, { instant: true });
    }
    if (item === section) break;
  }
  if (section.classList.contains("is-collapsed")) setSectionOpen(section, true, { instant: true });
}

// A section that opens while its top is above the screen grows into the page above
// the reader: keep their place by scrolling down by what it added.
function openKeepingPlace(section) {
  if (section.getBoundingClientRect().top >= 0) {
    setSectionOpen(section, true);
    return;
  }
  const before = section.getBoundingClientRect().height;
  setSectionOpen(section, true, { instant: true });
  window.scrollBy(0, section.getBoundingClientRect().height - before);
}

if (collapsibleSections.length && "IntersectionObserver" in window) {
  const opener = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      const section = entry.target;
      if (!entry.isIntersecting) return;
      opener.unobserve(section);
      if (section.dataset.userToggled !== "true") openKeepingPlace(section);
    });
  }, { rootMargin: "0px 0px -30% 0px" });

  collapsibleSections.forEach((section) => {
    section.classList.add("is-collapsible");
    const toggle = el("button", "section-toggle");
    toggle.type = "button";
    toggle.append(el("span", "section-toggle-icon", "▾"));
    toggle.addEventListener("click", () => {
      section.dataset.userToggled = "true";
      opener.unobserve(section);
      const open = section.classList.contains("is-collapsed");
      setSectionOpen(section, open);
      if (!open) section.scrollIntoView({ behavior: reduceMotion.matches ? "auto" : "smooth", block: "nearest" });
    });
    section.append(toggle);
    // Sections already on screen stay open; the rest wait for the scroll.
    const onScreen = section.getBoundingClientRect().top < window.innerHeight * 0.7;
    setSectionOpen(section, onScreen, { instant: true });
    if (!onScreen) opener.observe(section);
    // Tabbing into hidden content opens the section.
    section.addEventListener("focusin", (event) => {
      if (section.classList.contains("is-collapsed") && !event.target.classList.contains("section-toggle")) {
        section.dataset.userToggled = "true";
        openKeepingPlace(section);
      }
    });
  });

  // In-page links (menu, "Certifications") open their section before scrolling.
  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#"]');
    if (!link) return;
    const id = link.getAttribute("href").slice(1);
    if (id) openSectionFor(document.getElementById(id));
  }, true);
  if (location.hash.length > 1) openSectionFor(document.getElementById(location.hash.slice(1)));
  window.addEventListener("resize", () => {
    collapsibleSections.forEach((section) => {
      if (section.classList.contains("is-collapsed")) section.style.maxHeight = `${peekHeight(section)}px`;
    });
  }, { passive: true });
}

// ---- Profile link clicks, for the admin panel ------------------------------------------
// A click on Priyojit's LinkedIn, GitHub, email or phone link (or pentest-agent's PyPI
// page or pepy.tech badge) is reported with where it
// was: on the website (header, contact, family, footer, ...) or in the chatbot (a link
// in an answer, or in the chat window), so the admin panel can show them apart. The
// server counts each link once per browser, place and day, and stores nothing about the
// visitor. Resume PDF downloads are counted by the download link itself (?from=).
function linkTarget(link) {
  const href = link.getAttribute("href") || "";
  if (href.startsWith("mailto:")) return "email";
  if (href.startsWith("tel:")) return "phone";
  let url;
  try {
    url = new URL(href, window.location.href);
  } catch {
    return null;
  }
  const host = url.hostname.replace(/^www\./, "");
  if (host === "linkedin.com" || host.endsWith(".linkedin.com")) return "linkedin";
  // pentest-agent's PyPI page and its pepy.tech downloads badge.
  if (host === "pypi.org") return "pypi";
  if (host === "pepy.tech") return "pepy";
  // The footer's License link is a GitHub file, not a visit to the profile.
  if (host === "github.com" && !link.closest(".footer-links")) return "github";
  return null;
}

function linkPlace(link) {
  if (link.closest("#chat-widget")) return link.closest(".message-content") ? "answer" : "chat";
  if (link.closest("#agent-family-dialog")) return "family";
  if (link.closest(".site-header, header")) return "header";
  if (link.closest(".contact-section")) return "contact";
  if (link.closest("#work")) return "work";
  if (link.closest("footer")) return "footer";
  return "page";
}

function reportLinkClick(event) {
  if (event.type === "auxclick" && event.button !== 1) return;
  const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!link) return;
  const target = linkTarget(link);
  if (!target) return;
  const url = new URL("/api/clicks", window.location.origin);
  url.search = new URLSearchParams({ target, place: linkPlace(link) }).toString();
  // keepalive: the report still goes out when the link opens the mail app or leaves the page.
  fetch(url, { method: "POST", keepalive: true, credentials: "same-origin" }).catch(() => {});
}

document.addEventListener("click", reportLinkClick, true);
document.addEventListener("auxclick", reportLinkClick, true);

// The visitor counter on the page. Asked a moment after load, so this visit (counted
// when the page starts its session) is already in the total.
window.setTimeout(loadVisitorTally, 1500);

// ---- Light or dark view ------------------------------------------------------------------
// The sun/moon button in the header. text-prefs.js has already set data-theme before
// the page drew (the saved choice, otherwise the device's setting); this switches it,
// remembers the choice for every page of the site, and follows the device until the
// visitor picks one.
(function setUpThemeToggle() {
  const root = document.documentElement;
  const button = document.getElementById("theme-toggle");
  const themeColor = document.querySelector('meta[name="theme-color"]');
  const BAR = { dark: "#111a19", light: "#e5eeed" };

  function show(theme) {
    root.dataset.theme = theme;
    if (themeColor) themeColor.setAttribute("content", BAR[theme]);
    if (!button) return;
    const next = theme === "light" ? "dark" : "light";
    button.setAttribute("aria-pressed", String(theme === "light"));
    button.setAttribute("aria-label", `Switch to ${next} view`);
    button.title = `Switch to ${next} view`;
  }

  show(root.dataset.theme === "light" ? "light" : "dark");
  if (button) {
    button.addEventListener("click", () => {
      const theme = root.dataset.theme === "light" ? "dark" : "light";
      try { localStorage.setItem("view.theme", theme); } catch { /* private mode: this page only */ }
      show(theme);
    });
  }
  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: light)").addEventListener("change", (event) => {
      let saved = null;
      try { saved = localStorage.getItem("view.theme"); } catch { /* storage blocked */ }
      if (!saved) show(event.matches ? "light" : "dark");
    });
  }
})();
