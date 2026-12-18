// Resume viewer (PDF.js). Opens ?page=N and highlights the cited passages in
// yellow, found with fuzzy word matching (typos, plurals, reflowed lines).
// Passages come in the URL fragment as pairs, #p=<page>&q=<text>&p=..&q=..
// (the clicked one first; older links use ?q=<text> for ?page). Each passage is
// matched piece by piece, so all of it is highlighted even where the PDF's
// reading order differs (columns), and every cited passage is highlighted
// together, combined into one highlight where they meet or overlap.
// Text that can't be found with enough confidence is not highlighted.
// A search box finds and highlights any text.
// Everything is built with createElement/textContent (no innerHTML).
import * as pdfjsLib from "./vendor/pdfjs/pdf.min.mjs";

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL("./vendor/pdfjs/pdf.worker.min.mjs", import.meta.url).href;

const PDF_URL = "/api/resume/view";
const MAX_PIXEL_RATIO = 2.5;
const STOP_WORDS = new Set(
  ("a an and are as at be by for from has have he his i in is it its of on or our " +
   "the their to was were with this that these those using used use into across via " +
   "s1 s2 s3 s4 s5").split(" "),
);

const pagesEl = document.getElementById("viewer-pages");
const statusEl = document.getElementById("viewer-status");
const searchForm = document.getElementById("viewer-search");
const queryInput = document.getElementById("viewer-query");
const prevButton = document.getElementById("viewer-prev");
const nextButton = document.getElementById("viewer-next");
const countEl = document.getElementById("viewer-count");

const MAX_PASSAGES = 20;
const MAX_PASSAGE_CHARS = 2000;
const SEGMENT_WORDS = 16; // a passage is matched in pieces of about this many words
const MERGE_GAP_WORDS = 3; // highlights this close together are joined into one

const params = new URLSearchParams(window.location.search);
const requestedPage = Number.parseInt(params.get("page") || "1", 10);

/** The cited passages: [{page, text}], the clicked one first. */
function citedPassages() {
  const hash = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const pagesList = hash.getAll("p");
  const passages = hash.getAll("q").map((text, index) => ({
    page: Number.parseInt(pagesList[index] || String(requestedPage), 10),
    text: text.slice(0, MAX_PASSAGE_CHARS),
  }));
  const legacy = (params.get("q") || "").slice(0, MAX_PASSAGE_CHARS);
  if (!passages.length && legacy) passages.push({ page: requestedPage, text: legacy });
  return passages.filter((passage) => Number.isInteger(passage.page) && passage.text.trim()).slice(0, MAX_PASSAGES);
}

/** @type {{el: HTMLElement, words: Array<{norm: string, rect: number[]}>}[]} */
const pages = [];
let matches = [];
let current = -1;

const setStatus = (text) => { statusEl.textContent = text; };

// --- text normalisation and fuzzy word equality ---------------------------------

const normalize = (word) =>
  word.toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]/g, "");

const tokens = (text) => text.split(/\s+/).map(normalize).filter(Boolean);

function editDistance(a, b, limit) {
  if (Math.abs(a.length - b.length) > limit) return limit + 1;
  let previous = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    const row = [i];
    let best = i;
    for (let j = 1; j <= b.length; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      row[j] = Math.min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + cost);
      best = Math.min(best, row[j]);
    }
    if (best > limit) return limit + 1;
    previous = row;
  }
  return previous[b.length];
}

function similar(a, b) {
  if (a === b) return true;
  const shorter = Math.min(a.length, b.length);
  if (shorter >= 4 && (a.startsWith(b) || b.startsWith(a))) return true; // plurals, -ing
  if (shorter >= 5) return editDistance(a, b, shorter >= 8 ? 2 : 1) <= (shorter >= 8 ? 2 : 1);
  return false;
}

// --- matching -------------------------------------------------------------------

/** Best window of page words covering the query's distinct words, or null. */
function bestWindow(words, queryWords, minCoverage) {
  const distinct = [...new Set(queryWords.filter((w) => w.length > 1 && !STOP_WORDS.has(w)))];
  if (!distinct.length || !words.length) return null;
  // For each page word, which query words it matches.
  const hits = words.map((word) => distinct.flatMap((q, qi) => (similar(word.norm, q) ? [qi] : [])));
  const windowSize = Math.min(Math.max(Math.round(queryWords.length * 1.4) + 2, 4), 220);
  const counts = new Array(distinct.length).fill(0);
  let covered = 0;
  let best = { covered: 0, start: 0 };
  const add = (i, delta) => {
    for (const qi of hits[i]) {
      if (delta > 0 && counts[qi] === 0) covered += 1;
      counts[qi] += delta;
      if (delta < 0 && counts[qi] === 0) covered -= 1;
    }
  };
  for (let end = 0; end < words.length; end += 1) {
    add(end, 1);
    const start = end - windowSize + 1;
    if (start > 0) add(start - 1, -1);
    if (covered > best.covered) best = { covered, start: Math.max(start, 0) };
  }
  const needed = distinct.length <= 2 ? distinct.length : Math.max(3, Math.ceil(distinct.length * minCoverage));
  if (best.covered < needed) return null;
  // Trim the window to its first and last matching words.
  let first = best.start;
  let last = Math.min(best.start + windowSize - 1, words.length - 1);
  while (first < last && !hits[first].length) first += 1;
  while (last > first && !hits[last].length) last -= 1;
  return { start: first, end: last, score: best.covered / distinct.length };
}

/** Query words in pieces of about SEGMENT_WORDS; a short tail joins the last piece. */
function segments(queryWords) {
  const pieces = [];
  for (let start = 0; start < queryWords.length; start += SEGMENT_WORDS) {
    pieces.push(queryWords.slice(start, start + SEGMENT_WORDS));
  }
  if (pieces.length > 1 && pieces[pieces.length - 1].length < SEGMENT_WORDS / 2) {
    pieces[pieces.length - 2] = pieces[pieces.length - 2].concat(pieces.pop());
  }
  return pieces;
}

/** Word indices of a page covered by a passage, matched piece by piece. */
function passageWords(words, queryWords) {
  const covered = new Set();
  for (const piece of segments(queryWords)) {
    const found = bestWindow(words, piece, 0.6);
    if (found) for (let i = found.start; i <= found.end; i += 1) covered.add(i);
  }
  if (!covered.size) {
    // Pieces too short to match alone (a one-line passage): the whole passage.
    const found = bestWindow(words, queryWords, 0.5);
    if (found) for (let i = found.start; i <= found.end; i += 1) covered.add(i);
  }
  return covered;
}

/** Sorted word indices -> [start, end] ranges, joining small gaps. */
function toRanges(indices) {
  const sorted = [...indices].sort((a, b) => a - b);
  const ranges = [];
  for (const index of sorted) {
    const last = ranges[ranges.length - 1];
    if (last && index - last[1] <= MERGE_GAP_WORDS + 1) last[1] = index;
    else ranges.push([index, index]);
  }
  return ranges;
}

/** Exact (in-order, fuzzy-word) phrase matches, for the search box. */
function phraseMatches(words, queryWords) {
  const found = [];
  if (!queryWords.length) return found;
  for (let i = 0; i + queryWords.length <= words.length; i += 1) {
    const ok = queryWords.every((q, k) => {
      const word = words[i + k].norm;
      const isLast = k === queryWords.length - 1;
      return similar(word, q) || (isLast && q.length >= 2 && word.startsWith(q));
    });
    if (ok) found.push({ start: i, end: i + queryWords.length - 1 });
  }
  return found;
}

// --- highlights ---------------------------------------------------------------

function clearMarks(className) {
  pagesEl.querySelectorAll(`.viewer-mark${className ? `.${className}` : ""}`).forEach((el) => el.remove());
}

/** Draw yellow boxes over words start..end of a page, one box per line. */
function mark(pageIndex, start, end, className) {
  const page = pages[pageIndex];
  const boxes = [];
  for (let i = start; i <= end; i += 1) {
    const [x0, y0, x1, y1] = page.words[i].rect;
    const lineBox = boxes.find((box) => Math.abs(box[1] - y0) < (y1 - y0) * 0.5);
    if (lineBox) {
      lineBox[0] = Math.min(lineBox[0], x0);
      lineBox[2] = Math.max(lineBox[2], x1);
      lineBox[3] = Math.max(lineBox[3], y1);
    } else {
      boxes.push([x0, y0, x1, y1]);
    }
  }
  return boxes.map(([x0, y0, x1, y1]) => {
    const el = document.createElement("div");
    el.className = `viewer-mark ${className}`;
    el.style.left = `${x0 * 100}%`;
    el.style.top = `${y0 * 100}%`;
    el.style.width = `${(x1 - x0) * 100}%`;
    el.style.height = `${(y1 - y0) * 100}%`;
    page.el.append(el);
    return el;
  });
}

function scrollToMark(element) {
  element.scrollIntoView({ block: "center", behavior: "smooth" });
}

// --- search box ---------------------------------------------------------------

function showMatch(index) {
  pagesEl.querySelectorAll(".viewer-mark.is-current").forEach((el) => el.classList.remove("is-current"));
  current = index;
  const match = matches[index];
  match.elements.forEach((el) => el.classList.add("is-current"));
  if (match.elements[0]) scrollToMark(match.elements[0]);
  countEl.textContent = `${index + 1} of ${matches.length}`;
}

function runSearch() {
  clearMarks("is-search");
  matches = [];
  current = -1;
  const queryWords = tokens(queryInput.value);
  if (!queryWords.length) {
    countEl.textContent = "";
    prevButton.disabled = nextButton.disabled = true;
    return;
  }
  pages.forEach((page, pageIndex) => {
    for (const found of phraseMatches(page.words, queryWords)) {
      matches.push({ pageIndex, ...found });
    }
  });
  if (!matches.length && queryWords.length > 1) {
    // No exact phrase: fall back to the best fuzzy area.
    let best = null;
    pages.forEach((page, pageIndex) => {
      const found = bestWindow(page.words, queryWords, 0.6);
      if (found && (!best || found.score > best.score)) best = { pageIndex, ...found };
    });
    if (best) matches.push(best);
  }
  matches.forEach((match) => {
    match.elements = mark(match.pageIndex, match.start, match.end, "is-search");
  });
  prevButton.disabled = nextButton.disabled = matches.length < 2;
  if (matches.length) showMatch(0);
  else countEl.textContent = "No matches";
}

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  runSearch();
});
let searchTimer = null;
queryInput.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(runSearch, 250);
});
nextButton.addEventListener("click", () => matches.length && showMatch((current + 1) % matches.length));
prevButton.addEventListener("click", () => matches.length && showMatch((current - 1 + matches.length) % matches.length));

// Back: previous page of this site if there is one, otherwise the main page.
document.querySelector("[data-back]")?.addEventListener("click", (event) => {
  try {
    const previous = new URL(document.referrer);
    if (previous.origin === window.location.origin && window.history.length > 1) {
      event.preventDefault();
      window.history.back();
    }
  } catch {
    // no referrer: follow the link to the main page
  }
});

// --- rendering ----------------------------------------------------------------

/** PDF user-space point -> viewport pixels, using the viewport's transform. */
function toViewport(viewport, x, y) {
  const [a, b, c, d, e, f] = viewport.transform;
  return [a * x + c * y + e, b * x + d * y + f];
}

async function renderPage(pdf, number, cssWidth) {
  const page = await pdf.getPage(number);
  const base = page.getViewport({ scale: 1 });
  const ratio = Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO);
  const viewport = page.getViewport({ scale: (cssWidth / base.width) * ratio });

  const wrapper = document.createElement("section");
  wrapper.className = "viewer-page";
  wrapper.id = `page-${number}`;
  wrapper.setAttribute("aria-label", `Page ${number}`);
  const canvas = document.createElement("canvas");
  canvas.width = Math.floor(viewport.width);
  canvas.height = Math.floor(viewport.height);
  const label = document.createElement("span");
  label.className = "viewer-page-label";
  label.textContent = `Page ${number}`;
  wrapper.append(canvas, label);
  pagesEl.append(wrapper);
  await page.render({ canvas, canvasContext: canvas.getContext("2d"), viewport }).promise;

  // Word boxes as fractions of the page size (so highlights scale with it).
  const content = await page.getTextContent();
  const words = [];
  for (const item of content.items) {
    if (!item.str || !item.transform) continue;
    const [, , c, d, x, y] = item.transform;
    const height = Math.hypot(c, d) || item.height || 10;
    const length = item.str.length;
    for (const found of item.str.matchAll(/\S+/g)) {
      const norm = normalize(found[0]);
      if (!norm) continue;
      const startX = x + (item.width * found.index) / length;
      const endX = x + (item.width * (found.index + found[0].length)) / length;
      const [vx0, vy0] = toViewport(base, startX, y - height * 0.22);
      const [vx1, vy1] = toViewport(base, endX, y + height * 0.9);
      words.push({
        norm,
        rect: [
          Math.min(vx0, vx1) / base.width,
          Math.min(vy0, vy1) / base.height,
          Math.max(vx0, vx1) / base.width,
          Math.max(vy0, vy1) / base.height,
        ],
      });
    }
  }
  pages.push({ el: wrapper, words });
}

async function main() {
  let pdf;
  try {
    pdf = await pdfjsLib.getDocument({
      url: PDF_URL,
      isEvalSupported: false, // the site's CSP has no 'unsafe-eval'
      useWasm: false,
      enableXfa: false,
    }).promise;
  } catch {
    setStatus("Couldn't load the resume here. Use “Download PDF” instead.");
    return;
  }
  const pageNumber = Number.isInteger(requestedPage)
    ? Math.min(Math.max(requestedPage, 1), pdf.numPages)
    : 1;
  const cssWidth = Math.min(pagesEl.clientWidth - 12, 900);
  for (let number = 1; number <= pdf.numPages; number += 1) {
    await renderPage(pdf, number, cssWidth);
  }
  setStatus("");
  const target = pages[pageNumber - 1];

  // Every cited passage, combined per page: overlapping or touching passages
  // (chunks overlap) become one highlight instead of several partial ones.
  const coveredByPage = new Map();
  let clickedPage = null;
  citedPassages().forEach((passage) => {
    const pageIndex = Math.min(Math.max(passage.page, 1), pdf.numPages) - 1;
    const covered = passageWords(pages[pageIndex].words, tokens(passage.text));
    if (!covered.size) return;
    if (!coveredByPage.has(pageIndex)) coveredByPage.set(pageIndex, new Set());
    covered.forEach((index) => coveredByPage.get(pageIndex).add(index));
    // Open at the clicked passage (the first one found, in link order).
    if (!clickedPage) clickedPage = { pageIndex, first: Math.min(...covered) };
  });
  let scrollTarget = null;
  for (const [pageIndex, covered] of coveredByPage) {
    for (const [start, end] of toRanges(covered)) {
      const marks = mark(pageIndex, start, end, "is-cited");
      if (clickedPage && pageIndex === clickedPage.pageIndex && start <= clickedPage.first && clickedPage.first <= end) {
        scrollTarget = marks[0];
      }
    }
  }
  if (scrollTarget) {
    scrollToMark(scrollTarget);
    return;
  }
  // Not found (or nothing cited): just show the page, without highlights.
  target.el.scrollIntoView({ block: "start" });
}

main();
