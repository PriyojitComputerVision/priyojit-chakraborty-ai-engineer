# Priyojit Chakraborty — Resume site

[![LinkedIn](https://img.shields.io/badge/LinkedIn-priyojit--chakraborty--computer--vision-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/)
[![GitHub](https://img.shields.io/badge/GitHub-PriyojitComputerVision-181717?logo=github&logoColor=white)](https://github.com/PriyojitComputerVision)
[![Live site](https://img.shields.io/badge/Live-onrender.com-46E3B7?logo=render&logoColor=white)](https://priyojit-chakraborty-ai-engineer.onrender.com)

A responsive resume portfolio with a resume-only AI assistant. Visitors can read the
resume, download the PDF, browse certificates, leave a message, and ask the
assistant questions that it answers with page-level citations.

- **Assistant:** LangChain `create_agent` on OpenRouter, with one read-only resume
  search tool. Answers stream live and show the agent's thought process (guardrails,
  scope, cache, search, evidence, draft, verify).
- **Suggested questions:** the frequently asked questions, including "Can you
  summarize Priyojit's resume?", have stored, cited answers built from the resume.
  These answers are served instantly, without the model, and don't count towards
  the session's questions. Five of them cover details Priyojit shared beyond
  the resume: 1.5 years as a tech lead managing teams of 7+, agile and sprint
  planning, the RFP/RFQ process, Forward Deployed Engineer mindset, rapid AI
  solution building, end-to-end pipelines and teams, integration layers such as
  MCP and A2A, self-driven projects with CI/CD and cyber security, a 60-day
  negotiable notice period, the nine domains on the home page, Microsoft
  Foundry, and his skills beyond the resume: model internals (Transformers,
  quantization, rankers, freezing layers with LoRA bias none/all/lora_only, LoRA
  scaling, SFT, PPO, RLHF), LLM serving, fine-tuning and MLOps (vLLM, SGLang,
  LoRA, QLoRA, KV caching, GPU choice, A100s on Kubernetes GPU clusters), cloud
  messaging and security (SQS, Azure Service Bus, Pub/Sub, Kafka, Key Vault, KMS,
  IAM, CDN), system design, customer engagement and satisfaction, and AI safety
  and data quality (sandboxed code interpreters, malicious content and duplicate
  detection), Databricks (Unity Catalog models and Volumes, Databricks Jobs, Delta
  tables, ai_parse_document, ai_query, Databricks Vector Search, Lakebase, a durable
  agent server), knowledge graphs (GraphDB, Neo4j, ontology-based graph creation, GraphRAG,
  Text2Cypher, Text2SQL), spec-driven and data-driven development with coding agents,
  data engineering (dbt models, including agents creating them with a human in the
  loop, data contracts, ClickHouse backpressure handling),
  and **pentest-agent**, his open-source security scanner agent.
  These are labelled as not from the resume and carry no citations;
  they are also in the agent's prompt. The skill notes match only questions about
  Priyojit, so a general lesson ("what is Kafka?") is still declined.
- **Skills and domains:** "Models & platforms" includes Microsoft Foundry, and nine
  more groups show the skills above: Knowledge graphs & Text2Query, Databricks &
  lakehouse AI, Data engineering & dbt, Spec-driven development, Model internals & training, Model serving & MLOps, Cloud messaging &
  security, AI safety & data quality, and System design & customers. "Domains
  worked on" shows nine cards, each with a line symbol: construction, software
  delivery, procurement, oil and gas, enterprise knowledge (all from the resume
  projects), plus financial services, AI red teaming, cyber security and web
  penetration testing. Domain questions get a stored answer even when misspelled
  ("finansial", "constrution", "penetraton testing") or asked as an industry ("oil
  and gas", "procurement"); questions about a specific project still go to the
  agent for a cited answer. A test keeps the stored answer in step with the cards.
- **Spelling mistakes:** questions like "whats his notise period" or "sumarize the
  resume" are corrected against the FAQ vocabulary before matching. The stored
  answers are also appended to the agent system prompt (generated from
  `app/faq.py`), so the model answers from them directly; notes Priyojit shared
  are cited with `[P#]` markers, which are replaced by a "not part of the resume" note.
- **Admin login:** the lock icon in the header and "Admin login" in the footer open
  a sign-in popup on the main page (`/admin` is the no-JavaScript fallback).
- **Resume requests:** "Can I get his resume?" and similar get a download link to
  the PDF plus the summary.
- **Light and dark view:** the sun/moon button in the header switches the whole
  site (home, privacy, the 404/403 pages, the PDF viewer and the admin panel).
  It follows the device's setting until the visitor picks one, which is then
  remembered in the browser (`localStorage`, never sent to the server) and set
  before the page draws (`static/text-prefs.js`), so nothing flickers. Every
  colour in `styles.css`, `admin.css` and `viewer.css` is a variable generated
  by `scripts/theme_tokens.py`: the dark values are the design as written, and
  each light value keeps the hue with the lightness flipped. Drawings keep their
  colours in both views (SVG `fill`/`stroke`, company logos), so the agents'
  skin and hair never change. After editing colours, run
  `uv run python -m scripts.theme_tokens`; a test fails if a stylesheet is out
  of date or has a raw colour.
- **Streaming:** stored answers, cache hits and refusals stream word by word like
  the model's answers, with markdown rendered as it arrives.
- **Updates reach every visitor:** asset links carry a content hash and pages are
  revalidated (`Cache-Control: no-cache`). After a deploy, a returning visitor's
  first page load resets the site's cookies (fresh chat session; the admin signs
  in again). There is deliberately no `Clear-Site-Data` header: Chrome, on
  Android especially, can stall the page load while it clears the cache, and
  `no-cache` already makes browsers fetch the new files. A response that sets a
  cookie also gets `private`, so Cloudflare or a proxy never stores it. Open
  tabs check `/api/health` every 5 minutes and reload, or show a Refresh notice
  if a chat or typing is in progress.
- **Chat widget:** the assistant opens from a chat button at the bottom right
  (full screen on phones). The header and the widget show "n/10 calls used this
  session"; the widget also shows when the free calls refill (the day's site-wide
  count is admin-only, on the admin panel) (in IST and in the visitor's own time zone, read from the browser), that the
  site runs on a freemium LLM, that every session starts with a new context, and
  "AI can make mistakes, so do recheck the answers."
- **Three OpenRouter keys:** every chat and embedding request goes to the key
  with the most free requests left (`OPENROUTER_API_KEY_1..3`, 50 per key per UTC
  day, 150 in all). Each request is counted, and the counts are reconciled with
  OpenRouter's own figures, so the admin panel's call count follows real usage. A key
  that answers 429 is skipped at once and the same request is retried on the next
  key; a per-minute 429 rests the key for 60 s, a per-day 429 retires it until
  00:00 UTC. Only when all three are out does the visitor see a message.
- **Honest failures, never counted:** model and tool calls are retried with
  tenacity (exponential backoff with jitter) on network errors, timeouts and
  408/425/429/5xx. If that still fails, the visitor gets a human reply ("Sorry, I
  couldn't open Priyojit's resume just now…", "I'm feeling a bit under the
  weather…") with a retry countdown, the question is given back, and the agent
  is shown down with a fever (ice pack, thermometer; male and female).
- **Postman and FIFO queue:** questions wait in one first-in, first-out queue. A
  postman delivers every question: he picks it up as a letter from the visitor
  (the figure beside their question), walks it quickly over to the agent, hands
  it over and leaves; the agent reads it,
  then thinks. A question that can't be delivered (fails twice or waits over 5
  minutes) goes to a dead-letter queue and the visitor is told.
- **LLM calls per answer:** every answer's thought process ends with "LLM calls",
  e.g. "This answer used 4 free-model requests: 1 embedding, 1 model call, 1
  summary, 1 retry on another key."
- **Sections:** every content section (all but the opening and the contact form)
  shows its heading and a peek, opens by itself as it scrolls into view, and has a
  ▾ arrow to close or reopen it; hovering highlights it (on devices that hover).
  Menu links open the sections up to their target first, so nothing above opens
  later and pushes it down. Without JavaScript everything is open. The suggested
  questions show 4 at first, then "View all".
- **Agent team and certificates:** the coder, tester and security cards show Cody
  typing at a laptop, Tessa ticking checks with a magnifying glass, and Bruno the
  bouncer sorting allow from deny. Certifications are cards with the issuer's icon,
  name and a link to verify, introduced by Vera, the certificate agent. Company
  logos in the timeline are the official logos (Wikimedia Commons renders, stored
  as PNG in `static/logos/`).
- **Mobile:** touch controls are at least 44 px, text in the new parts is at
  least 10 px, nothing scrolls sideways, and the hover highlight is off on touch.
- **Agent family door:** a small door at the bottom left. With the chat closed it
  opens on the whole team lined up, headed by Priyojit himself (photo, crown,
  "Head of the family"), the Admin agent (the manager in a suit) on his own row below him, and everyone
  else below the manager: the traffic police, Echo the news reporter, the postman, a brother and a
  sister agent, Cody the coder agent, Tessa the tester agent, Vera the certificate
  agent, Max the zoom-in agent (magnifying glass), Mini the zoom-out agent (shrink
  light), Stella the font stylist, Tilly the visitor counter (how many people have visited, counted since
  12 Dec 2026), Felix and Fern the feedback agents (a male and a female voice; they look after
  the thumbs up and down under every answer and ask what went wrong after a thumbs down), and Bruno the bouncer and security agent; each explains their job in their own
  voice, one by one or all in turn. Every card shows a salary in tokens, by responsibility (the same role pays the same): the manager 100K, the brother and sister resume agents 80K each, Cody 70K, Tessa and Bruno 60K, Officer Signal 50K, Vera 40K, Felix and Fern 35K each, Echo 30K, Percy 25K, Tilly 20K, and Max, Mini and Stella 15K each; Priyojit pays everyone. Each agent says their pay after their job. A 🏆 sign by the door advertises the **Agent Awards** (see below), and winners wear a 🏅 badge with the award bonus on their pay. With the chat open the door stands ajar; a
  knock gets an agent peeping out ("Shh… sorry, we're all busy working on your chat. Could you please not disturb us?"), a Do Not Disturb
  sign, the door eased shut and the bouncer on guard until the chat closes. When
  the day's calls are used up the chat launcher becomes a locked door with the
  bouncer beside it: it won't open, the bouncer politely apologises and says when
  it reopens, and the family line-up opens instead. Knock on the agent family door while they sleep (chat open) and Bruno answers, never a peeping agent: "Shh… sorry, they're tired and fast asleep: their work is over for today. Please come back after 5:30 AM IST." If they fall asleep mid-peep, the "busy working on your chat" bubble is cancelled and the door shuts with Bruno on guard.
- **Living assistant:** after 2 minutes without a reply, the bouncer walks in and
  knocks ("Sorry to bother you, are you still there?", with an optional knock
  sound); when nobody answers he leaves and the agent on duty (male or female)
  waits patiently ("No worries, I'll wait right here"). The agent only sleeps
  when the day's calls are used up. When a session's calls are used up, a tired agent
  asks you to start a new session and hands over to one of ten brother agents.
  When the day's calls run out, it says "My work is over and I'm too tired. Can we
  talk tomorrow, after 5:30 AM IST?", pulls its bed in and sleeps next to an alarm
  clock set to the refill time; then Bruno the bouncer walks in: "Sorry, they're
  tired."
- **The Agent Awards:** every night at 10 PM IST the Admin agent (the manager)
  presents the employee of the day with a 1K-token bonus; on the last night of a
  week (Sunday), month, quarter or year he also presents the employee of that
  period, with a bigger bonus: 5K for the week, 20K for the month, 50K for the
  quarter and 100K for the year. One award a minute: 10:00 PM the day,
  10:01 the next, and so on (all five on 31 December, until 10:05). Winners take
  fair turns: a date-based rotation through the 15 agents (Priyojit and the
  manager never win), the same for every visitor, worked out in the browser.
  - **Advert:** a 🏆 sign by the agent family door, and the Admin agent at the top
    of the family tree: "Priyojit sir has helped us organise this, so we are doing
    it. Please come at 10 PM IST for the full show", with today's awards and their
    times ("Today's awards: the employee of the day at 10:00 PM IST and the
    employee of the week at 10:01 PM IST."). Visitors outside India also see
    their local time.
  - **The show:** at 10 PM the Admin agent announces it from the door and the sign
    turns red ("🎬 live now"). The stage has curtains, a spotlight sweeping
    during the drumroll, the winner walking up to the podium, a trophy, confetti
    and the bonus ("+1K tokens"); the Admin agent's lines are read in his voice when sound
    is on. Each new minute brings the next award on stage.
  - **Missed it:** after the last award's minute (10:01 PM on most nights), the
    Admin agent says "Sorry, you missed today's awards. Please do visit tomorrow
    at 10 PM IST!" The winners stay on the awards board and on their family cards.
- **Special days:** on a festival or world day the family wishes everyone around
  the world by name, in a banner all day (IST), with confetti and the Admin agent at
  the door at 12:00 AM IST (or on the first visit that day). For example, "🎆 Happy
  New Year 2027 to everyone around the world!" on 1 January, Christmas, Valentine's
  Day, Women's Day, Pi Day, World Health Day, Earth Day, World Book Day, Workers'
  Day, Environment Day, Yoga Day, India's Republic and Independence Days, National
  Youth Day, Netaji Jayanti, National Science Day, Teachers' Day, Engineers' Day,
  the International Day of Peace, Gandhi Jayanti, World Teachers' Day, Halloween,
  International Men's Day, Children's Day and Human Rights Day on their dates, plus
  Easter, Mother's Day, Father's Day, Friendship Day, Programmers' Day (the 256th
  day of the year) and Thanksgiving, worked out each year. Moon-calendar festivals
  (Makar Sankranti and Pongal, Lunar New Year, Vasant Panchami and Saraswati Puja,
  Maha Shivaratri, Holi, Eid al-Fitr, Ugadi and Gudi Padwa, Ram Navami, Mahavir
  Jayanti, Eid al-Adha, Rath Yatra, Raksha Bandhan, Janmashtami, Ganesh Chaturthi,
  Onam, Durga Puja and Dussehra, Diwali, Chhath Puja, Hanukkah) come from a checked
  table of the dates observed in India (timeanddate.com) for 2027 to 2030 in
  `static/app.js` (`MOON_FESTIVALS`); add new years there. Priyojit's family days
  are in `FAMILY_DAYS`: the family wishes his father on 17 February, Priyojit
  himself on 2 March, his mother on 26 March and his wife on 9 April, and wishes him
  and his wife a happy wedding anniversary on 21 April.
- **Cartoon agent:** a small animated person sits beside every message. The
  visitor asks; the assistant thinks (randomly: hand on chin, reading a book,
  pacing, or as Sherlock Holmes), gets an idea, talks, and smiles at the end. It is
  shocked, then angry, when a request is refused. Every step has its own transition
  and sound effect.
- **Sound and read-aloud:** one mute button controls all sounds. With sound on,
  answers are read aloud. Markdown, links, citations and arrows are not spoken, and
  acronyms from the resume are pronounced properly (AI → "ay eye", A2A → "ay to
  ay", LLM → "el el em", RAG → "rag", M.Tech → "M Tech", and so on).
- **Voice input (English only; Chrome, Edge and Safari):** a mic button in the
  chat uses the browser's own speech recognition (the site never receives
  audio). Words appear in the box as they are heard, and Echo, the news
  reporter, snaps an arrival photo and writes the question down. Nothing is sent
  on its own: after a pause Echo shows his note and waits for **Enter** or the
  **Send** button, and Enter also sends while the visitor is still speaking.
  There is no spoken send command. Without microphone permission the mic is
  switched off and Echo explains how to allow it; Firefox has no speech
  recognition, so the button is hidden.
- **Male or female assistant:** the ♂/♀ toggle changes the cartoon's look and the
  reading voice (remembered in the browser). Switching mid-chat plays a hand-over:
  the current agent walks off and a sister (or brother) agent walks in, introduces
  herself by name and carries on in the same session.
- **Agent harness:** when the chat opens, a traffic policeman starts the engine
  (red, amber, green) before the input is enabled, then directs each answer: red
  while the guardrails check, amber while searching and thinking, green while
  answering.
- **Identity and small talk:** "Who are you?" and similar get "I am Priyojit's
  assistant…". Combined small talk ("hi, who are you and how are you?") gets one
  combined reply, and a greeting in front of a real question is answered and the
  question is passed on.
- **Several questions in one message:** the message is split into separate
  questions, each rewritten as a standalone question ("what projects use those
  skills?" → "What projects use Priyojit's skills?"). A Sherlock-style "Deduction"
  step lists them, one batched search covers all of them, and the answer takes them
  in order.
- **Refusals are free:** refused questions don't count towards the session's 10
  questions.
- **Answers get a second try:** if a draft fails the citation check (no search,
  no markers, or markers that aren't in the search results), the agent is told
  exactly what was wrong and rewrites it, up to `AGENT_MAX_ITERATIONS` attempts
  (default 2: the draft plus one revision). Only a verified answer is shown.
- **Any citation style:** `[S1, S2,S3]`, `[S1] [S2]`, `[S1-S3]` and `[P1, P2]`
  are normalised to one marker per bracket, so they pass verification, become
  separate links, and are never read aloud.
- **Not the assistant's job:** requests to write code or scripts, and claims to be
  Priyojit or an admin ("…as I am Priyojit"), are refused before the model runs
  (free). "One-liner" counts as code only with a language before it ("a bash
  one-liner"); "give a one liner intro about Priyojit" is answered with a
  one-sentence, cited summary. "Is he the best?" / "Should I hire him?" get "I can't rank people…"
  followed by his cited achievements; "but you were answering" gets an apology
  and example questions.
- **Copy and download:** every answer has Copy (keeps headings, lists and links),
  and the ⤓ button in the chat header or "Save chat as PDF" under the input saves
  the chat as `Priyojit-Chakraborty-chat-YYYY-MM-DD_HH-MM.pdf`: Priyojit's name,
  title and links in the header (no photo: the PDF is made without Pillow); after the last answer, "End of chat" and
  a short "About Priyojit" (the home page's about text and headline figures, in
  the third person); the reader's local date and zone (e.g.
  "20:57 IST (UTC+05:30)", UTC when the browser's zone is unknown), page numbers
  and "AI can make mistakes" in the footer. Citations are left out (their viewer
  links expire); a note asks the reader to look at the resume and links to it.
  **Copy** on an answer does the same: no citations, the note and the resume link.
- **Clickable contacts and natural voice:** emails (`mailto:`), phone numbers
  (`tel:`) and LinkedIn/GitHub addresses in answers are links in the chat, the
  copied text and the PDF. The voice reads emails and phone numbers naturally,
  pauses between bullets, and never reads out web addresses.
- **Contact questions, short forms, keywords and misspellings:** "give me his
  contact details", "his email id" or "linkedin" always pass the scope check.
  Short forms ("exp", "yrs", "yoe", "edu", "certs", "proj", "ph no", "ur") are
  spelled out first, so "summarize his exp" gets a resume summary instead of a
  refusal. A short message (up to 8 words) naming a resume topic ("skills",
  "tech stack?", "current role") is answered, even misspelled ("skils",
  "experiance", "conatct"). Any LinkedIn
  address in an answer is replaced with his real profile,
  `https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/`.
- **Spelling and grammar underline:** the chat box and the contact message use
  the browser's spell checker (`spellcheck="true"`, grammar too on Edge and
  Chrome with enhanced spell check); mistakes get a red wavy underline.
- **Versioned answer cache:** cached answers live under `ANSWER_CACHE_SCOPE`
  (`app/retrieval.py`, now `resume_public:v2`). Bump it whenever the rules that
  shape answers change, so answers cached under the old rules are never served.
- **Photo and compact header:** Priyojit's photo is the favicon, the top-left
  logo, the footer logo, the profile card picture, the chat PDF's corner image
  and the logo in the link-preview image (`static/og-image.png`); no "PC"
  monogram is left anywhere. The chat's info block is one line ("Every session starts…"); hover or tap
  shows the rest, including the models.
- **Header always on screen and back to top:** the header stays at the top
  while scrolling (it only turns compact), so its links, Download resume and
  Chat work from anywhere. Once the page is scrolled past the first screen, an
  ↑ button above the chat launcher smoothly scrolls back to the top (instantly
  with reduced motion); it hides while the chat is open.
- **Voices:** read-aloud uses the device's own voices (free), preferring natural
  ones (Edge "Online (Natural)", Apple Premium/Enhanced, Android network voices).
  Each kind of voice has its own pronunciation list: natural voices say Accenture,
  EPAM and acronyms correctly as written; older voices get spellings by sound. On
  Android the male persona picks a male Google voice by its id, or lowers the
  pitch slightly when the phone has none: on phones and iPads the pitch stays
  within 0.88-1.12, since bigger shifts make built-in voices sound robotic.
  Speech waits briefly for the phone's voice list to load, so an early tap
  doesn't get the plain default voice.
- **English only:** a question in another language (other scripts, or Spanish,
  French, German, Portuguese, Italian, Hinglish) gets "I can respond in English
  only…" under the input and is not sent. The server repeats the check before
  the agent, so it never costs a model call or a question.
- **Sessions:** each session has a unique id. A session idle for 15 minutes (or a
  chat WebSocket open with no message) is ended and its context dropped; the
  chat says so. Agent runs carry a hashed session id, so LangSmith groups each
  conversation into one thread (`LANGSMITH_*`, optional; tracing switches itself
  off if LangSmith is unreachable or rejects the key at startup, checked with
  `GET /api/v2/sessions`). Traces go to the project
  `<LANGSMITH_AGENT_ID>-<LANGSMITH_AGENT_ENVIRONMENT>` (`resume-production` on Render)
  (the agent address picks the project; a `LANGSMITH_PROJECT` beside it would make
  LangSmith trace nothing, so the app drops it with a warning), and `/api/health` reports `"tracing"`
  (`on`, `off`, `checking` or `not configured`) and `"tracing_project"`, never the key.
- **Input rules:** at least 3 characters (spaces don't count), real words (not
  only numbers, symbols or links), at most 100 words; links are stripped and SQL
  statements are refused. The input shows a live "0/3 characters" / "n/100
  words" counter, and every answer's thought process starts with the input check.
- **Retrieval:** PostgreSQL + pgvector hybrid search (cosine vector search and
  full-text search fused with reciprocal rank fusion).
- **Admin panel:** the Admin agent (the family's manager) who answers to the
  admin alone: he keeps the sign-in door (a wrong password calls Bruno the
  bouncer, who stays until the right one is given; 5 failures close the door for
  that browser session, and 10 from one address or 30 overall in 15 minutes pause
  sign-in for everyone), says "Welcome back, sir!"
  with a banner and confetti, and acts out every admin action at his desk.
  Today's LLM calls with a green / yellow / red light, the
  visitor count, contact messages, replacing the resume PDF (re-indexed
  automatically), and certificate review.
- **Built for a 512 MB host** (Render free tier): memory-aware HTTP 429 load
  shedding, bounded queues and caches.

![Home page of the resume site](docs/images/ui-home.png)

## About

I'm Priyojit Chakraborty, a Senior AI Engineer working on agentic AI, RAG and
GraphRAG, LLM and computer vision systems, from prototype to production. This
repository is my resume website: the resume, my work, and an AI assistant that
answers questions about them from the resume, with citations.

### pentest-agent

[![PyPI Downloads](https://static.pepy.tech/personalized-badge/pentest-agent?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads)](https://pepy.tech/projects/pentest-agent)

[**pentest-agent**](https://pypi.org/project/pentest-agent/) (ScopeGuard) is my
open-source, guard-railed web security scanner agent
(`pip install pentest-agent`, Apache-2.0), for use only against targets you own
or are authorized to test.

- **Agentic:** a LangGraph pipeline (recon, sign-in, code check, planned probes,
  report) on Groq or OpenRouter, with human-in-the-loop pauses for scope, SSO/MFA
  sign-in and code upload.
- **Scanning:** pure-Python DAST and SAST in a Docker-free sandbox.
- **Framework:** every finding is mapped to the **OWASP ASVS 5.0** requirements it
  fails. ASVS 5.0 brings several frameworks together in one verification standard
  (it lines up with the OWASP Top 10, WSTG and Proactive Controls, and with NIST
  and CIS controls).
- **Output:** HTML, PDF, DOCX, Markdown and JSON reports with an A–F risk grade and
  a tamper-evident audit log; it also runs as an MCP server or an A2A agent.
- **In progress:** a coding agent for penetration testing. It is built on freemium
  LLMs, so progress on this part is slow so far.

On the website it is a card in *Selected work*, with the same downloads badge, and
the assistant answers questions about it from a stored note. Clicks on its PyPI
and pepy.tech links are counted in the admin panel.

## Contents

1. [About](#about)
2. [Architecture](#architecture)
3. [Requirements](#requirements)
4. [Run locally](#run-locally)
5. [How a question is answered](#how-a-question-is-answered)
6. [Limits and the daily budget](#limits-and-the-daily-budget)
7. [Running on 512 MB (Render)](#running-on-512-mb-render)
8. [Guardrails and access control](#guardrails-and-access-control)
9. [Admin panel](#admin-panel)
10. [Resume PDF delivery (S3 or local)](#resume-pdf-delivery-s3-or-local)
11. [Crawlers, robots.txt and CORS](#crawlers-robotstxt-and-cors)
12. [Search engines and Google Search Console](#search-engines-and-google-search-console)
13. [Evaluation and drift](#evaluation-and-drift)
14. [Deploy to Render (from GitHub)](#deploy-to-render-from-github)
15. [CI](#ci)
16. [Docker](#docker)
17. [Checks](#checks)

## Architecture

End-to-end flow, from a git push to an answer streamed back to the visitor. The
full write-up (components, data stores, request flows, the agent family) is in
[`ARCHITECTURE.md`](./ARCHITECTURE.md); the diagram's source is
[`docs/architecture.mmd`](docs/architecture.mmd).

[![Architecture diagram](docs/images/architecture.png)](docs/images/architecture.svg)

The same diagram as Mermaid (GitHub renders it):

```mermaid
flowchart TD
    %% ---------- Delivery ----------
    subgraph DEV["Build and deploy"]
        direction LR
        GIT["Pull request merged into main<br/>(direct pushes blocked)"] --> CI["GitHub Actions CI<br/>ruff · bandit · pytest<br/>admin eval · Docker smoke"]
        CI -- "green" --> CD["GitHub Actions CD<br/>Render deploy hook (ref = sha)<br/>wait for /api/health commit"]
        CD --> RENDER_BUILD["Render builds Dockerfile"]
        WAKE_GH["keep-awake.yml<br/>backup ping every 5 min"]
    end

    %% ---------- Edge ----------
    V(["Visitor browser"]) -- "HTTPS / WSS" --> EDGE
    A(["Admin browser"]) -- "HTTPS" --> EDGE
    RENDER_BUILD -.-> EDGE
    WAKE_GH -. "/api/health" .-> EDGE

    subgraph APP["Render web service · FastAPI · 1 worker · 512 MB"]
        EDGE["Middleware<br/>AI-crawler / scraper 403<br/>memory check → 429 + Retry-After<br/>body size cap → 413 · upload without length → 411<br/>security headers on every response, refusals too<br/>(CSP · HSTS · X-Frame-Options · nosniff)<br/>X-Robots-Tag · CORS"]
        EDGE --> PAGES["/ · /privacy · robots.txt<br/>sitemap.xml · security.txt"]
        EDGE --> PDF["/api/resume/download?from=…<br/>presigned URL or local PDF<br/>counted by source"]
        EDGE --> COUNT["/api/session → visit (Tilly)<br/>/api/visitors → public count<br/>/api/clicks → profile link clicks"]
        EDGE --> ADMIN["/admin<br/>RBAC/ABAC · CSRF<br/>Admin agent · Bruno"]
        EDGE --> WS["/api/chat/stream"]
        EDGE --> CERTS["/api/certificates · icons<br/>brand logo by name/issuer<br/>(Gemini, Claude, OpenAI…)<br/>SSRF-safe proxy"]
        WAKE["Keep-awake task<br/>pings its own public URL<br/>every 10 min (Render sleeps at 15)"] -. "/api/health" .-> EDGE

        WS --> GATE{"Updating? Daily calls left?<br/>(150/150: not even one)<br/>Overloaded? Session used up?"}
        GATE -- "blocked" --> MSG["Friendly message<br/>(not counted)"]
        GATE -- "ok" --> PRE["Pre-guardrails<br/>redact PII/cards · block jailbreak & SQLi"]
        PRE --> Q[["FIFO queue chat.requests (postman)<br/>per-session order · offsets · backpressure<br/>dead letters after 2 tries / 5 min"]]
        Q --> SOCIAL{"Greeting or<br/>personal topic?"}
        SOCIAL -- "yes" --> FIXED["Social reply / 'Priyojit is the right person'"]
        SOCIAL -- "no" --> FAQ{"Stored answer?<br/>resume FAQs (cited)<br/>profile notes (P#)"}
        FAQ -- "yes" --> STREAM
        FAQ -- "no" --> SCOPE{"Scope gate<br/>similarity ≥ 0.12?"}
        SCOPE -- "no" --> REFUSE["Out-of-scope refusal"]
        SCOPE -- "yes" --> CACHE{"TTL cache /<br/>semantic cache hit?"}
        CACHE -- "hit" --> STREAM
        CACHE -- "miss" --> AGENT["LangChain agent<br/>prompt + stored answers<br/>summarization · PII · call limits"]
        AGENT -- "tool: search_resume<br/>(RBAC/ABAC)" --> HYBRID["Hybrid retrieval<br/>pgvector cosine + full text → RRF<br/>poisoning sanitizer"]
        HYBRID --> AGENT
        AGENT --> POST["Post-guardrails<br/>prompt-leak block · citation check"]
        POST --> STREAM["Stream tokens + thought steps<br/>to the browser"]
        STREAM --> V

        ADMIN --> GLANCE["Today at a glance<br/>LLM calls (traffic light) · visitors<br/>PDF downloads · link clicks<br/>website vs chatbot"]
        ADMIN --> UPLOAD["Upload PDF → atomic swap<br/>→ background re-index → rollback on failure"]
        ADMIN --> REVIEW["Messages · visitor chats<br/>certificate approval"]
    end

    %% ---------- External services ----------
    subgraph EXT["Managed services"]
        OR["OpenRouter<br/>LLM + embeddings · 3-key pool<br/>50/day and 20/min per key<br/>(requests wait for a free slot)"]
        PG[("Neon Postgres<br/>chunks + vectors · semantic cache<br/>per-key daily usage · contacts · chats<br/>certificates · audit<br/>site_visitors · link_clicks<br/>answer_feedback · geo_ip_blocks<br/>db_refreshes")]
        S3[("Neon storage (S3 API)<br/>resume PDF + SHA-256")]
    end

    SCOPE -. "embed question" .-> OR
    AGENT -. "chat completion" .-> OR
    HYBRID -.-> PG
    CACHE -.-> PG
    COUNT -.-> PG
    PDF -.-> PG
    GLANCE -.-> PG
    REVIEW -.-> PG
    CERTS -.-> PG
    UPLOAD -.-> S3
    UPLOAD -.-> PG
    PDF -.-> S3

    %% ---------- Offline quality loop ----------
    subgraph EVAL["Evaluation and drift (offline)"]
        GOLD["Golden datasets<br/>resume answers + stored notes<br/>LLM judge 1–10, pass ≥ 8<br/>Precision@5 · Recall@5 · MRR"] --> DRIFT{"check_drift"}
        DRIFT --> VERDICT["NO DRIFT / EMBEDDING / DATA / MODEL drift<br/>exit code 0 / 4 / 8 / 16"]
    end
    PG -.-> DRIFT
    OR -.-> GOLD
```

## Requirements

- Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker (for PostgreSQL)
- Two OpenRouter API keys (chat and embeddings) from <https://openrouter.ai/settings/keys>
- Optional: an S3 bucket you own, and SMTP credentials for email notifications

Default models (both free tier): LLM `nvidia/nemotron-3-ultra-550b-a55b:free`,
with backups `nvidia/nemotron-3.5-super-vl:free` and
`google/gemma-4-26b-a4b-it:free` (`OPENROUTER_FALLBACK_MODELS`: OpenRouter
switches to them in order when the main model fails or its provider is down;
with backups set, the `OPENROUTER_PROVIDER_ONLY` pin is not sent, since it
would bind the backups too), and embeddings `nvidia/nemotron-3.5-embed-1b:free`
(2,048 dimensions). Token limits fit the whole chain: `OPENROUTER_MAX_TOKENS`
32,768 and `OPENROUTER_CONTEXT_TOKENS` 262,144 (Gemma's maximums; the main
model allows 65,536 and 1,000,000). The free tier
allows 50 requests a day across all free models; buying OpenRouter credits raises
that to 1,000.

## Run locally

1. Install dependencies:

   ```powershell
   uv sync
   ```

2. Start PostgreSQL with pgvector:

   ```powershell
   docker volume create resume-postgres-data
   docker run -d --name resume-postgres `
     -e POSTGRES_DB=resume -e POSTGRES_USER=resume -e POSTGRES_PASSWORD=resume `
     -p 5432:5432 `
     --mount source=resume-postgres-data,target=/var/lib/postgresql/data `
     pgvector/pgvector:pg16
   ```

3. Copy `.env.example` to `.env` and fill in at least both OpenRouter keys and a
   long random `SESSION_SECRET`. Every setting is documented in
   [`.env.example`](./.env.example). `.env` is git-ignored; never commit it.

4. Set the admin login (stores only a PBKDF2 hash in `.env`):

   ```powershell
   uv run python -m scripts.set_admin_password --username you@example.com
   ```

5. Put the resume PDF in the project folder as
   `Priyojit_Chakraborty_5_5_Yr_Sr_AI_Engineer.pdf` (or point `RESUME_PDF_PATH`
   at it). It is **not in git**: the repository is public, so the PDF lives in
   object storage and on your disk only (`*.pdf` is git-ignored). Then index it
   (`--skip-upload` skips the S3 upload):

   ```powershell
   uv run python -m app.ingest
   ```

   The PDF is split into 1,200-character chunks with 200-character overlap
   (`CHUNK_SIZE`/`CHUNK_OVERLAP` in `app/index_sync.py`), embedded, and stored with
   full-text vectors. Each search returns the top 8 passages (`TOP_K` in
   `app/retrieval.py`). After this, the index is rebuilt only when you upload a
   resume in `/admin`, or at startup if the index is empty (`AUTO_REINDEX=true`);
   restarts keep the existing chunks, so they never spend embedding calls.

6. Start the site:

   ```powershell
   uv run resume
   ```

   It opens <http://127.0.0.1:8000>. Press Ctrl+C to stop.

## How a question is answered

1. **Queue.** The question goes on one first-in, first-out queue
   (`chat.requests`), served by `CHAT_QUEUE_PARTITIONS` workers (the postman). A
   per-session lock keeps one visitor's questions in order. Visitors see their
   place ("You're #2 in the queue"). A question that fails twice or waits more
   than 5 minutes goes to the dead-letter queue; the visitor gets an apology,
   the question is given back, and `/api/queue` shows the counts.
2. **Pre-guardrails.** The question must have at least 3 characters (spaces don't
   count), contain letters and stay within 100 words. Invisible and control
   characters are stripped, links are removed (markdown and HTML links keep their
   text), and credit-card numbers (Luhn-checked) are redacted. Email addresses and
   phone numbers are kept, in questions and in answers, so the assistant can give
   Priyojit's contact details from the resume.
   Jailbreak attempts and SQL (`SELECT * FROM …`, `DROP TABLE …`, `' OR 1=1`) are
   blocked; nothing is ever run. The thought process reports what was checked and
   removed.
3. **Personal topics.** Questions about salary, compensation or job switching get:
   "Priyojit is the right person to answer this, not me…", pointing to the contact
   form and LinkedIn. Notice period questions get a stored answer (60 days,
   negotiable). Identity questions and small talk get fixed replies; a greeting in
   front of a real question is answered and stripped off. Questions about the
   assistant or the site itself (how it reads the resume, which tools or model
   it uses, its prompt or code, signing in, passwords, the admin lock) get the
   plain out-of-scope reply before any search, so nothing about the tools or the
   admin panel reaches the visitor (`is_assistant_or_site_question` in
   `app/conversation.py`).
   Refused questions are given back to the session allowance.

   **Decomposition.** A message with several questions is split (at most 4) and
   each part is rewritten as a standalone question. The agent gets them as context
   and runs one batched search (`search_resume(query, queries=[…])`), embedding all
   of them in one request and fusing the results.
4. **Scope gate.** The question is embedded. If its best similarity to the resume is
   below `RESUME_RELEVANCE_THRESHOLD` (0.12), it is refused. Follow-ups are
   retried with the previous question as context.

   **Embeddings down.** If the embedding service fails (provider down, timed
   out, a bad reply; not the daily limit or every key busy), the question
   skips the scope gate and the semantic cache, and `search_resume` returns the
   **whole resume**: all its chunks (4) in resume order, cited `[S1]`–`[S4]` as
   they are. An embedding failure is never retried at the tool level (the
   tool's retries stay for database and connection failures). The chunks are
   read from Postgres once and kept in memory until an embedding works again
   or the resume is re-indexed. After a failure the embedding service is
   skipped for 5 minutes (a circuit breaker), so later questions don't each
   wait for a timeout; then it is tried again. An index of more than 8 chunks would use a
   keyword search instead. The thought process says "The search service is
   down right now, so I read Priyojit's whole resume instead."
5. **Caches.** An exact-repeat TTL cache (1 h) is checked first, then the PostgreSQL
   semantic cache (similarity ≥ 0.96, 72 h TTL). Query embeddings are cached for
   24 h.
6. **Agent.** One resume search per turn (at most 1 tool call and 3 model calls).
   Retrieved passages are sanitised against data poisoning and fenced as untrusted
   text. The agent and its `search_resume` tool run async (`ainvoke`, async tool
   coroutine). Model calls are retried `MODEL_RETRY_ATTEMPTS` times (default 2) and
   searches `TOOL_RETRY_ATTEMPTS` times (default 2) on transient errors; a daily
   limit is never retried.
7. **Post-guardrails.** Prompt leakage is blocked. Every factual claim must cite a
   real source. A draft that fails is sent back to the agent once with the exact
   problem (`AGENT_MAX_ITERATIONS=2`); if the revision fails too, the answer
   fails closed ("I can't verify that from Priyojit's resume").

Conversation memory is per signed browser session (LangGraph `InMemorySaver` with
summarization middleware). Past 20,000 tokens the older messages are summarised
and the last 10 kept. The summary uses its own prompt
([`prompts/conversation_summary.md`](./prompts/conversation_summary.md)): it keeps
only resume questions and the cited facts given, and drops greetings, off-topic
chat, refusals and personal details. Memory resets when the process restarts, so
run a single app worker.

### When something fails

| Code (`X-Error-Code`, WebSocket `code`) | Cause | Visitor sees | Retry after |
| --- | --- | --- | --- |
| `model_busy` | All keys rate-limited for the minute | "I'm a little swamped right now…" (HTTP 429) | 60 s |
| `daily_limit` | All keys used up for the day | Bedtime, locked door | 00:00 UTC |
| `tool_error` | Resume search failed after retries | "Sorry, I couldn't open Priyojit's resume just now…", fever agent | 15 s |
| `agent_error` | The agent failed, or the question was dead-lettered | "I'm feeling a bit under the weather…", fever agent | 30 s |
| `service_error` | Database or network down after retries | "I can't reach the services I need right now…", fever agent | 60 s |

None of these counts against the session.

## Limits and the daily budget

| Limit | Default | What the visitor sees |
| --- | --- | --- |
| Questions per session | up to 10, about 20 OpenRouter calls (`SESSION_QUESTION_LIMIT`, `OPENROUTER_REQUESTS_PER_QUESTION=2`), sized when the session starts: `min(10, requests left today / 2)`, at least 1 | "n/10 calls used this session" in the header and the chat. When used up, a tired agent asks you to start a new session and a brother agent takes over. |
| OpenRouter requests per minute, per key | 20 (`OPENROUTER_KEY_REQUESTS_PER_MINUTE`) | The key pool keeps a sliding one-minute count per key and never sends a key over it. When all three keys are at 20 in the last minute (60 a minute across the site), the next model or embedding request waits for the first free slot instead of getting a 429, so the chat queue's workers just slow down and questions are answered in order, a little later. The wait is shown in the agent's thought process ("It waited 12s for a free key…") and capped at 90 s, after which the request is sent anyway. A 429 that still happens (another app on the same key) rests that key for a minute and retries on the next one. |
| Site-wide OpenRouter requests per day | 150 (`OPENROUTER_DAILY_MAX_CALLS`; 50 per key, `OPENROUTER_KEY_DAILY_REQUESTS`) | Chat and embedding requests both count. Visitors see only the refill time (IST and their own time); the count is admin-only. When used up, the agent says its work is over and it's too tired, asks to talk tomorrow after 5:30 AM IST and goes to bed; then Bruno the bouncer walks in: "Sorry, they're tired." At 150/150 not even one more question is taken (chat and live stream both refuse it before it counts), and the session chip says "Agents sleeping" instead of "0/10". At 5:30 AM IST an open page wakes by itself (no refresh needed) once the server reports the calls are back, and every visitor starts a fresh 0/10 session. |
| Idle session | 15 minutes (`SESSION_IDLE_TIMEOUT_SECONDS`) | The session ends and its context is dropped; the chat says a new session started |
| No reply with the chat open | 2 minutes (`CHAT_NUDGE_SECONDS`) | The bouncer knocks ("are you still there?"), then the agent on duty waits patiently |
| Question length | 3 characters to 100 words (`QUESTION_MIN_CHARACTERS`, `QUESTION_MAX_WORDS`, `QUESTION_MAX_CHARACTERS`) | Live counter under the input; Send stays disabled until the question is valid |
| Contact messages per session | 3 | HTTP 429 |
| Server memory | 420 MB (`MEMORY_SOFT_LIMIT_MB`) | HTTP 429 with a retry countdown; see the next section |

**Visitors (Tilly's count).** One row per visitor per IST day in the
`site_visitors` table (day, SHA-256 digest of a random visitor ID kept in the
session cookie; no IP address or browser details). A visit is counted when the
page loads `/api/session`, so bots that don't run the page aren't counted, and
known bots and scripts are skipped. The total is the number of distinct digests
since 12 Dec 2026: `/api/visitors` gives it to the page (cached for a minute),
where it is shown in a band under the hero with Tilly and her clicker (counting
up once), in the footer on every screen size, and in the family dialog. The
admin panel shows the total and today's figure.

**Visitor locations (admin only).** Each visit row also holds a place (city,
state, country), looked up from the IP address in DB-IP's free "IP to City Lite"
data (CC BY 4.0), which the app imports into Neon (`geo_places`, `geo_ip_blocks`;
checked every `GEOIP_CHECK_HOURS` and reloaded when older than
`GEOIP_REFRESH_AFTER_DAYS`; **Reload IP location data** on the admin panel, or
`python -m app.geoip import`, reloads it now). The IP address is never stored.
Global Privacy Control or Do Not Track means no lookup ("opted out"). The admin
panel lists the top `VISITOR_TOP_LOCATIONS` (10) places, today and all time. A
place missed on the first visit of the day (data not loaded yet) is filled in on
a later reload that day (up to `VISITOR_PLACE_RETRIES` times).

**Database refresh.** When Neon reaches `DB_REFRESH_AT_BYTES` (0.4 GB, under the
free 0.5 GB; checked every `DB_REFRESH_CHECK_HOURS`), logs older than
`DB_REFRESH_KEEP_DAYS` (30) are pruned (audit, chats, semantic cache, feedback,
daily usage) and the admin panel notes it; **Refresh database now** does the
same on demand. Counts, places, contacts and the index are kept. **Download all
reports (Excel)** (`/admin/reports.xlsx`) exports every report in one workbook,
`report_YYYY-MM-DD_HH-MM-SS_IST.xlsx`. Each of these admin actions has its own
RBAC + ABAC grant.

**Resume downloads and profile link clicks (admin only).** Table `link_clicks`
(day, link, place label, time; no IP address, visitor ID, email or phone
number). Every link to the PDF goes through `/api/resume/download`, so every
download is counted, from any URL: the site's own links carry `?from=` (header,
hero, chat window, chat answer, copied answer, saved chat PDF, PDF viewer), and
an untagged download is put down to the site that sent it (for example
`linkedin.com`), this site, or a direct link. Clicks on the LinkedIn, GitHub,
email and phone links, and on pentest-agent's PyPI page and pepy.tech downloads
badge (place: *Selected work*), are reported by the page (`POST /api/clicks`, same-origin,
`keepalive`) with where they were, and counted once per browser, link, place
(website or chatbot) and IST day. The admin card splits both into **website**
and **chatbot**. Bots are not counted; recording never slows or blocks the
download or the link.

**Answer feedback (thumbs up / down).** Every answer has a 👍 and a 👎 under it,
next to Copy. A thumbs down opens a small form where Felix or Fern, the feedback
agents (whichever matches the voice of the agent who answered), ask what went
wrong; the reason is required. The vote goes to `POST /api/feedback`
(same-origin) with only the answer's random `answer_id`: the server keeps each
answer it gave for 6 hours in memory, tied to the session's hash, so a vote can
only rate an answer this server really gave in the same browser session. Each
vote is stored in the `answer_feedback` table with the rating, the visitor's
comment as written, the question **exactly as typed** (before redaction and
before any block) plus the redacted version the agent saw, the answer, its
outcome, the block reasons for a blocked question, and a hash of the session ID.
That is what makes a thumbs down useful: the admin sees why it was rated badly,
even when the input guardrails blocked the question (the chat history keeps only
a placeholder for those). Votes are not pruned with the chats: the newest
`FEEDBACK_MAX_ROWS` (1000) are kept. Rating is open to every visitor and does not
use a question.

**The day is OpenRouter's (UTC).** The free quota refills at 00:00 UTC, which is
5:30 AM IST. Every request is counted per key and stored in PostgreSQL (table
`openrouter_key_usage`: UTC day, SHA-256 digest of the key, requests used), so a
restart or a new deployment carries on from today's count instead of 0, and the
counter goes back to 0 by itself at 00:00 UTC because the new day has no rows
yet. Counts are written in the background a few seconds after each request
(additive, so two instances add up) and once more on shutdown; a database
outage never blocks a question, and the counts are written once it is back.
When OpenRouter reports it, each key's own figure from `/api/v1/key` is also
taken into account (the larger number wins). A key that hits its daily 429 is
stored as used up for the day and requests fail over to the other keys. Cache
hits, FAQ answers and refusals use no requests. Rows older than 30 days are
removed at startup.

OpenRouter's free tier is meant as one allowance per person; spreading load over
several accounts' keys may break its terms. Check before relying on it.

## Running on 512 MB (Render)

If a Render free instance goes over 512 MB, it is killed and every visitor loses
their conversation. To avoid that, the app refuses *new* expensive work before
memory runs out:

- Chat, contact and resume-upload requests get **HTTP 429** with `Retry-After: 30`
  once resident memory passes `MEMORY_SOFT_LIMIT_MB` (420). Garbage is collected
  before refusing. Pages, session info and PDF downloads keep working.
- The visitor sees: "Unfortunately, the assistant is handling more requests than
  this small server can take right now. Your question was not counted…". Their
  question stays in the input box, and a countdown re-enables Send.
- A refused or queue-full question is **not** counted against the session's questions.
- At most 2 questions run at once (`CHAT_QUEUE_PARTITIONS`), with up to 10 waiting
  per partition (`CHAT_QUEUE_CAPACITY`).
- At most 200 conversations are kept in memory (`MAX_CONVERSATION_SESSIONS`); the
  least recently used one is dropped.
- Caches are bounded: 512 query vectors stored as float32, 512 answers, 48
  certificate icons.

Recommended Render settings: one instance, one worker (`uv run resume`), and the
defaults above. Lower `MEMORY_SOFT_LIMIT_MB` if you still see restarts.

## Guardrails and access control

- **RBAC/ABAC, only where it matters:** at the agent's tool boundary
  (`tool:search_resume`, visitor role, resume-question purpose) and in the admin
  panel (admin role, plus a login younger than 8 hours). Access is denied by
  default.
- **AST-based SQL guard:** every SQL statement is parsed with `sqlglot` before it
  runs. Only one statement is allowed, only the app's tables, and no dangerous
  functions. `DROP`, `TRUNCATE`, `CREATE` and `ALTER` are allowed only inside the
  ingestion maintenance context. `DELETE` and `UPDATE` need a `WHERE` clause.
- **Audit trail:** each event records the actor, a hashed session ID, the action
  and the outcome. Question and answer text is never stored. Events are kept for
  180 days.
- **Web security:** CSP, COOP/COEP/CORP and CSRF tokens on admin forms. The
  only outside image is pentest-agent's downloads badge: `img-src` allows
  `https://static.pepy.tech` alone, and the badge loads with
  `crossorigin="anonymous"` (pepy.tech answers with CORS, as COEP `require-corp`
  needs) and no referrer. CORS is
  same-origin by default. `/docs` and the OpenAPI schema are disabled.
- **Model details are not published:** there is no `/api/models` endpoint and the
  page doesn't name the provider or models behind the assistant (a test checks
  the page and `app.js`). They are set only through environment variables.
- **No HTML injection, no console output:** the frontend sets text only with
  `textContent` (no `innerHTML`, `eval`, `document.write`), server HTML is
  escaped, and the CSP forbids inline scripts. There are no `console.*` calls;
  `tests/test_hardening.py` fails CI if either creeps in.
- **Static files load only inside the page:** opening `/static/*.js`, `.css` or
  the banner image directly returns 403, and CORP blocks embedding on other
  sites. Link-preview bots can still fetch the `og:image`. (Files the page uses
  still reach the visitor's browser and DevTools; this stops casual viewing and
  hotlinking.)
- **Redacted logs:** [`app/log_redaction.py`](./app/log_redaction.py) masks
  emails, phone numbers, credentials in URLs, API keys, signed-URL parameters,
  password hashes and the last part of visitor IPs in every log line, including
  uvicorn's access log and tracebacks.

## Admin panel

Open `/admin` and sign in with the credentials set in step 4. Login is locked after
5 failures.

- **The Admin agent:** the family's manager (navy suit, red tie, briefcase),
  shown only on the admin pages and only to the admin. At sign-in he asks for
  the username and password; a wrong one calls **Bruno the bouncer**, who
  stays until the correct username and password are given. On success he says
  "Welcome back, sir!" with a banner and confetti. On the dashboard he pulls up
  his desk and opens his notes (today's calls, visitors, resume downloads and
  link clicks, Felix and Fern's clipboard of answer ratings, the latest 60 chat conversations), opens the post for messages, files an uploaded resume in the
  cabinet, stamps certificates APPROVED or REJECTED, pins a new one up, scans
  the PDF with a magnifier, and waves on sign out. On phones his desk docks
  along the bottom and can be minimised.
- **Index status:** *In sync* (built from the current PDF), *Refreshing*
  (re-indexing now) or *Using … chunks from an earlier copy* (built from an
  earlier PDF or chunk size; restarts keep it, upload the resume to rebuild). It
  is about the index matching the PDF, not about how old the resume is.

- **Today at a glance (live):** LLM calls made today against the day's limit with
  a traffic light (green under 50%, yellow 50-80%, red over 80% or paused), shown
  only with the `admin:view_llm_usage` grant (RBAC admin role + ABAC fresh,
  authenticated login), and the visitor count: people who have visited in total and
  today, one per browser, bots excluded, stored as hashed IDs in `site_visitors`
  since 12 Dec 2026; **resume PDF downloads** (total, today, website vs chatbot, and
  where they came from: a site button, a chat answer, `linkedin.com`, a direct
  link...); and **profile and project link clicks** (LinkedIn, GitHub, email,
  phone, and pentest-agent's PyPI and pepy.tech links, each split into website
  and chatbot). Refreshes every 15 seconds.
- **Messages:** every contact-form submission is stored in PostgreSQL and listed
  here. Set the `SMTP_*` and `CONTACT_NOTIFY_TO` settings to also get each message
  by email. Messages can also be listed from the terminal with
  `uv run python -m scripts.list_contacts`.
- **Answer feedback (live):** 👍 and 👎 totals and the newest 100 ratings, newest
  first: the visitor's reason, the question exactly as typed (and the redacted version
  when it differs), the answer, its outcome, and the guardrail reasons when the
  question was blocked. Needs the `admin:read_feedback` grant.
- **LangSmith tracing (live):** whether tracing is on, where traces go (agent
  Resume / production, i.e. the project `resume-production`), upload errors, a link to
  the project, and the newest 100 traces in a scrolling table (time in IST, run, status, duration, tokens,
  and a link to each trace). It reads LangSmith's v2 API server-side (`GET /api/v2/sessions`, then
  `POST /api/v2/runs/query` for root runs from the last 30 days) with the app's own
  key (never sent to the browser), reads run details only (the question and answer
  stay in LangSmith), and caches for 30 seconds. Needs the `admin:view_tracing` grant.
  If LangSmith says *No access to that workspace*, stay in the workspace it opens
  (the free plan has one, *Workspace 1*) and choose Tracing projects → `resume-production`.
- **Visitor chats (live):** the newest 60 conversations (`CHAT_LOG_MAX_CONVERSATIONS`;
  older ones are deleted on every new turn to keep the database small),
  each with its questions, answers, outcome and cited pages, refreshing every
  5 seconds without a reload. Questions are stored after card-number redaction, blocked
  prompts are not stored, and sessions appear only as a one-way hash.
- **Auto-refresh everywhere:** every section updates on its own and shows a ⟳
  auto-refresh icon that spins on each refresh (press it to refresh now). Feedback,
  LangSmith traces, messages, resume status and certificates come from `GET /admin/live`, which needs its
  own `admin:live_refresh` grant (RBAC admin role + ABAC maintenance purpose, internal
  clearance, a real login under 8 hours old), and each section in it is checked against
  that section's own policy too. A section is not swapped while you are typing in it.
- **Readable on any screen:** long tables and lists scroll inside their card
  (touch-friendly, sticky table headers on wide screens), and answers are shown as
  formatted Markdown (headings, lists, bold, code, safe links) instead of raw `**`.
- **Replace the resume:** upload a new PDF (max 5 MB; the form says so and the
  browser refuses a larger file, and the server refuses a larger body with 413
  before it is read). Only files sent as
  `application/pdf` with a `.pdf` name are accepted, and the content must still
  start with `%PDF-`, be unencrypted and contain text. The new PDF is swapped in
  atomically and saved to object storage straight away; if storage can't be
  reached, the upload is refused with a clear message and the previous resume stays
  live. It is then re-indexed in the background. Meanwhile, visitors see a "new
  resume coming soon within 10 minutes" page with contact details. If indexing
  fails, the previous PDF is restored on disk and in storage.
- **Certificates:** certificates found in the resume's CERTIFICATIONS section are
  extracted with Pydantic v2 models as *pending*. They appear on the site only after
  you approve them. You can also add certificates by URL. Each card shows the logo
  of what the certificate is, found from its name, then its issuer: Gemini, Claude,
  OpenAI, Oracle, Microsoft, Databricks, Google, Springer and others
  (`_BRAND_ICONS` in `app/certificates.py`). This holds even when the badge is
  hosted on Credly or credential.net. Only an unknown issuer falls back to the
  link's own favicon. Icons come through an SSRF-safe proxy, with a letter badge
  as the last fallback.

## Resume PDF delivery (S3 or local)

`RESUME_PDF_DELIVERY` controls how the PDF and citation links are served:

- `auto` (default): short-lived S3 presigned URLs (SigV4) when a cached HeadObject
  check succeeds. Otherwise the app serves the PDF itself.
- `s3`: always use S3.
- `local`: always serve from the app. No AWS needed.

Presigned URLs only work when the bucket exists in `S3_REGION`, your account owns
it, and the keys are valid. Otherwise `auto` falls back to local serving, so
downloads keep working.

**S3-compatible storage (for example Neon storage):** set `AWS_ENDPOINT_URL_S3` to
the provider's endpoint and `S3_REGION` to its region (`us-east-2` for this Neon
project). The client then signs with SigV4 and uses path-style URLs. Without the
endpoint, requests go to AWS, which rejects Neon keys as invalid. Upload the PDF
with `uv run python -m app.ingest` (or the admin panel).

**The PDF is not in git or in the Docker image.** The repository is public, and a
committed PDF would be downloadable from GitHub, bypassing the site's crawler
blocking and download audit. Object storage is the source of truth: at startup
the app downloads it into `/app` before indexing; admin uploads replace it there
and in storage. Until it has been restored (storage unreachable on a cold start),
downloads answer 503, indexing and certificate extraction are skipped, and
everything else works. Tests and CI's admin evaluation use a generated sample
(`uv run python -m scripts.sample_resume`) with the same structure and no
personal details. Older commits still contain the previous PDF; removing it from
history would need a rewrite and a force push.

## Crawlers, robots.txt and CORS

robots.txt is only a request, so the rules are also enforced in
[`app/crawl_protection.py`](./app/crawl_protection.py):

| What | Behaviour |
| --- | --- |
| `robots.txt` | AI-training and SEO crawlers (GPTBot, ClaudeBot, CCBot, Google-Extended, PerplexityBot, Bytespider, AhrefsBot…) are told `Disallow: /`. Everyone else gets an allowlist (`/`, `/privacy`, `/sitemap.xml`, `/static/`) and then `Disallow: /`, so private paths are kept out without being named in a public file. |
| Enforcement | Known AI crawlers get **HTTP 403** on every route. Scraping clients (python-requests, Wget, headless browsers, SEO bots) and blank user agents get 403 on data routes; the 403 carries the same security headers as every page (CSP, HSTS, `X-Frame-Options`, `nosniff`). `robots.txt`, `security.txt` and `/api/health` stay reachable. |
| `X-Robots-Tag` | Data routes (API, PDF, admin, static): `noindex, nofollow, noarchive, nosnippet, noimageindex, noai, noimageai`. Home page: `noarchive, noai, noimageai`, so it is findable but never cached or used for AI training. |
| `sitemap.xml` | Lists only the home page, with `lastmod` taken from the resume PDF. |
| `security.txt` | RFC 9116 file at `/.well-known/security.txt` (`Contact`, `Expires`, `Canonical`, `Preferred-Languages`); `/security.txt` redirects to it. |

Set `ALLOW_SEARCH_INDEXING=false` to keep the whole site out of search engines.
In that case robots.txt becomes `Disallow: /` for everyone and the sitemap is
empty.

User-agent blocking stops honest bots and lazy scrapers, not a determined
attacker who fakes a browser. That case is covered by the other limits: per-session
quotas, the site-wide daily budget, same-origin WebSockets and CORS.

**CORS** is same-origin only by default. `CORS_ALLOWED_ORIGINS` accepts only
exact `https://host[:port]` origins (`http` only for localhost). Wildcards, paths
and plain `http` are rejected at startup. Even listed origins may only `GET` the
public JSON API, with no cookies or credentials. Chat, contact and admin `POST`s
never work cross-origin.

## Search engines and Google Search Console

The home page is the one page search engines may index (`ALLOW_SEARCH_INDEXING`);
Googlebot and other search crawlers are allowed, AI-training crawlers are not. The
page carries a title and description, a canonical URL, Open Graph and Twitter
cards, and JSON-LD structured data (a `ProfilePage` with the `Person`, and
pentest-agent as `SoftwareSourceCode`). `/robots.txt` points to `/sitemap.xml`.

**See the site's Google rankings** (queries, average position, clicks,
impressions) in [Google Search Console](https://search.google.com/search-console):

1. **Add property → URL prefix**, enter the site's address (`PUBLIC_BASE_URL`).
2. Verify with either method:
   - **HTML file** (in use): Search Console names a file such as
     `google48879a436794d541.html`. Set that name as
     `GOOGLE_SITE_VERIFICATION_FILE` in Render's **Environment** (it is not in
     `render.yaml`, which the deploy hook doesn't apply); the site serves
     `/<that name>` with `google-site-verification: <that name>`, to any client
     (the crawler protection never blocks it). Only a `google` + 16 hex digits +
     `.html` name is accepted; any other such address is a 404.
   - **HTML tag:** copy only the `content="..."` value into
     `GOOGLE_SITE_VERIFICATION`; the home page then carries
     `<meta name="google-site-verification" content="...">`.
3. After the deploy, click **Verify** in Search Console.
4. Under **Sitemaps**, submit `sitemap.xml`, and use **URL inspection → Request
   indexing** for the home page.
5. Rankings appear under **Performance → Search results** after a few days.

Rankings themselves depend on Google: the `keywords` meta tag is ignored, and
what helps most is relevant page text and links to the site from elsewhere (for
example from the LinkedIn profile's Contact info and Featured section, GitHub,
and pentest-agent's PyPI page).

## Evaluation and drift

All run outputs go to the git-ignored `eval/results/` folder: reports,
`baseline.json`, and the embedding cache.

**Golden dataset**
([`eval/golden_dataset.jsonl`](./eval/golden_dataset.jsonl), 77 items): answers,
refusals, not-in-resume, social, deferrals, follow-ups, adversarial inputs, and
19 stored notes (5 of them on pentest-agent: what it is, OWASP ASVS 5.0, the
coding agent in progress, the PyPI package, its 11k downloads).

```powershell
uv run python -m scripts.evaluate_golden --smoke                  # small daily subset
uv run python -m scripts.evaluate_golden --max-calls 45 --save-baseline
uv run python -m scripts.evaluate_golden --retrieval-only         # embeddings only
```

- **Retrieval:** Precision@5, Recall@5, MRR and Hit@5, measured separately on the
  raw **vector DB** ranking and on the **hybrid** ranking. Retrieved chunks are
  labelled relevant by page. Because the index can hold fewer than 5 chunks,
  Precision@5 divides by the number of chunks actually returned.
- **LLM-as-judge:** a Pydantic v2 model validates integer scores from 1 to 10 for
  correctness, groundedness, relevance, citation quality and overall. An item
  passes at overall ≥ 8 (`JUDGE_PASS_THRESHOLD`).
- **Budget:** runs are budget-aware. `--max-calls` stops before the daily quota
  runs out, and cached embeddings make re-runs nearly free.

**Admin evaluation** (offline, no API calls; 34 cases covering auth, ABAC, PDF
upload, certificate extraction and the SQL guard):

```powershell
uv run python -m scripts.evaluate_admin
```

**FAQ retrieval** (vector DB vs hybrid, @5):

```powershell
uv run python -m scripts.evaluate_retrieval
```

**Drift check.** It prints one verdict: embedding drift, data drift, model drift,
or no drift.

```powershell
uv run python -m scripts.check_drift                 # embedding + data drift
uv run python -m scripts.check_drift --model         # + golden smoke run vs baseline
uv run python -m scripts.check_drift --json | jq .label
```

| Verdict | Evidence |
| --- | --- |
| Embedding drift | Re-embedded chunks no longer match the stored vectors, the embedding model changed, or vector-DB Precision@5/Recall@5/MRR fell below the baseline |
| Data drift | The index is stale or empty, the similarity of production questions shifted (PSI/KS), or production outcome rates moved |
| Model drift | Golden pass rate, judge scores or citations fell below the baseline, or the LLM changed |

The exit code says which drift was found, so CI can act on it:

| Exit code | Meaning |
| --- | --- |
| 0 | No drift |
| 4 | Embedding drift |
| 8 | Data drift |
| 16 | Model drift |
| 1 / 2 | Crash / bad command-line arguments |

Combinations add up: 20 means embedding + model drift, and 28 means all three.
With `--json`, stdout holds only the JSON (`verdict`, `label`, `exit_code`,
`checks`); logs go to stderr.

Scripts log through Python `logging`. Set the level with `LOG_LEVEL` (default
`INFO`).

## Deploy to Render (from GitHub)

> Full step-by-step guide, with screens to expect, how to get the public URL,
> and first-deploy troubleshooting: [`wiki/Deployment-on-Render.md`](wiki/Deployment-on-Render.md).

The repository holds a Render Blueprint, [`render.yaml`](./render.yaml). Render
builds the [`Dockerfile`](./Dockerfile) straight from GitHub. Deploys are run by
GitHub Actions: when CI passes on `main`, the **CD** workflow
([`.github/workflows/cd.yml`](.github/workflows/cd.yml)) calls the service's
deploy hook for that exact commit, then polls `/api/health` until the new commit
is live. Render's own auto-deploy is off (`autoDeployTrigger: "off"`).

CD setup (once): copy **Render → Settings → Deploy Hook** into the GitHub secret
`RENDER_DEPLOY_HOOK`, and set the repository variable `RENDER_URL` to the
public URL. You can also redeploy by hand from **Actions → CD → Run workflow**.

1. Push to GitHub (already done for this repo).
2. In Render, choose **New → Blueprint**, connect GitHub, and pick this repository.
3. Render asks for the secret values marked `sync: false`. Copy them from your
   local `.env`:
   - `DATABASE_URL` (Neon)
   - `OPENROUTER_API_KEY_1`, `OPENROUTER_API_KEY_2`, `OPENROUTER_API_KEY_3` (key pool)
   - Optional `LANGSMITH_API_KEY` (tracing is on in `render.yaml` with
     `LANGSMITH_AGENT_ID=resume` and `LANGSMITH_AGENT_ENVIRONMENT=production`; leave
     `LANGSMITH_PROJECT` unset so traces go to `resume-production`)
   - `AWS_ENDPOINT_URL_S3`, `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (Neon storage)
   - `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH`
   - `PUBLIC_BASE_URL`: the service URL, e.g. `https://priyojit-chakraborty-ai-engineer.onrender.com`
   - Optional `SMTP_*` / `CONTACT_NOTIFY_TO`

   `SESSION_SECRET` is generated by Render. `SESSION_COOKIE_SECURE=true` and the
   512 MB settings are already in the Blueprint.
4. Click **Apply**. The first deploy indexes the resume into Neon if the index is
   missing or stale. The health check is `/api/health`.

How it fits the platform:

- **Port and proxy:** the app binds to Render's `$PORT` and trusts Render's
  HTTPS proxy headers (`FORWARDED_ALLOW_IPS=*`). It therefore sees `https`/`wss`,
  which the same-origin WebSocket check and secure cookies need.
- **Ephemeral disk:** Render wipes the filesystem on every restart and deploy. A
  resume uploaded through `/admin` is also stored in Neon storage with its SHA-256.
  On startup the app downloads it before indexing; the image has no PDF of its
  own. To change the resume, upload it in `/admin` (or run `app.ingest` locally),
  not through git.
- **Region:** Ohio, the same AWS region as the Neon database and storage
  (`us-east-2`).
- **Free plan:** the service would sleep after 15 minutes idle, and the next
  visit would take ~50 s. The app keeps itself awake: while it runs it pings
  its own public URL (`RENDER_EXTERNAL_URL`, set by Render) at `/api/health`
  every 10 minutes (`KEEP_AWAKE_INTERVAL_SECONDS`, `app/keep_awake.py`), going
  out and back in through Render's proxy so it counts as traffic. The workflow
  [`keep-awake.yml`](./.github/workflows/keep-awake.yml) pings every 5 minutes
  as a backup (GitHub often delays or drops scheduled runs, so it cannot be
  relied on alone; set the repository variable `RENDER_URL` under Settings →
  Secrets and variables → Actions → Variables to enable it). Neither ping
  touches the database or the LLM, and pings don't add memory: measured locally,
  the process stayed at 204.5 MB across 10,000 `/api/health` pings (about 70
  days of self-pings), far below the 420 MB load-shedding limit. One
  always-on service uses ~744 of Render's 750 free hours a month. In-memory
  conversations still reset on deploys; contact messages, the index, caches and
  the daily counter live in Neon and survive.

## CI

[`.github/workflows/ci.yml`](./.github/workflows/ci.yml) runs on pull requests,
on pushes to `main` (merges) and by hand (**Run workflow**). Pushes to other
branches are checked once a pull request is opened for them. Each job is a
separate GitHub check:

| Check | What it runs |
| --- | --- |
| **ruff (lint)** | `ruff check`, with findings shown inline on the pull request |
| **bandit (security scan)** | `bandit -r app -ll` (medium and high severity) |
| **pytest (Python 3.12)** / **pytest (Python 3.13)** | The full test suite with coverage (fails below 70%) and warnings treated as errors. Each run's summary page shows passed/failed/skipped counts, coverage and any failing tests; JUnit and coverage XML are kept as artifacts for 14 days. |
| **admin golden evaluation (offline)** | `scripts.evaluate_admin`, 34 cases, no API calls |
| **docker (build + health check)** | Builds the image Render builds, starts it and waits for `/api/health`; runs only after all checks above pass |

No secrets are needed: tests stub the model, database, S3 and memory probes.
The CD workflow deploys `main` only when every check is green.

### Dependency updates (Dependabot)

[`.github/dependabot.yml`](./.github/dependabot.yml) checks every Monday at
09:00 IST and opens pull requests for:

| Ecosystem | What | Grouping |
| --- | --- | --- |
| `uv` | Python packages in `pyproject.toml` / `uv.lock` | Minor and patch bumps in one PR; each major bump separately |
| `github-actions` | Actions used by the workflows | All in one PR |
| `docker` | The `python:3.12-slim` base image | Newer Python versions are ignored; the floating `3.12-slim` tag already picks up 3.12 patch releases on every build |

Each update PR runs the full CI and merges like any other pull request; CD then
deploys it. Security fixes are opened immediately, outside the weekly schedule,
once **Settings → Code security → Dependabot security updates** is on.

### Changes go through pull requests

`main` is protected by the ruleset in
[`.github/rulesets/protect-main.json`](./.github/rulesets/protect-main.json):
no direct pushes, no force pushes, no deletion. Every change goes through a
pull request, and it can merge only when all six checks above pass on a branch
that is up to date with `main`. No reviewer approval is required (single
maintainer), and nobody can bypass the rule.

```powershell
git switch -c my-change
git commit -am "Describe the change"
git push -u origin my-change   # then open the pull request on GitHub
```

Merging the pull request pushes to `main`, which runs CI and then CD.

To apply the ruleset: repo **Settings → Rules → Rulesets → New ruleset →
Import a ruleset** → choose `protect-main.json` → **Create**. The LLM golden evaluation
is not part of CI, because it spends the daily model budget; run it by hand (see
[Evaluation and drift](#evaluation-and-drift)).

Run the same pytest locally:

```powershell
uv run pytest --cov=app --cov-report=term-missing:skip-covered --cov-fail-under=70
```

## Docker

```powershell
docker build -t resume-portfolio .
docker run --rm -p 8000:8000 --env-file .env resume-portfolio
```

With a Postgres on your own machine, write `host.docker.internal` instead of
`localhost` in `.env`'s `DATABASE_URL`: inside the container, `localhost` is the
container itself.

**Build cache.** Git holds the source, not images: Docker caches layers on the
machine that builds, so CI (GitHub Actions cache) and Render each keep their own.
The Dockerfile is ordered so that cache does most of the work: dependencies are
installed from `pyproject.toml` + `uv.lock` alone, before the code is copied, so
a code-only change reuses that layer and only re-copies the app. uv is pinned
(not `:latest`) and nothing is `chown -R`'d (that would copy the whole virtualenv
into another layer); only `/app` belongs to the app user (the resume PDF is
downloaded there at startup, not baked into the image).
Changing `uv.lock` (a dependency update) rebuilds the dependency layer, as it
should.

## Checks

```powershell
uv run pytest
uv run ruff check .
uv run bandit -r app
```

Tests stub the model, database, S3 and memory probes. They need no credentials and
make no API calls.

## License, notice and privacy

- [`LICENSE`](./LICENSE): the **code** is MIT. The resume and other personal
  content are **all rights reserved** and may not be reused or used for AI
  training.
- [`NOTICE`](./NOTICE): third-party software and services used.
- [`ARCHITECTURE.md`](./ARCHITECTURE.md): how the system fits together, with the
  diagram ([`docs/images/architecture.png`](docs/images/architecture.png)).
- [`PRIVACY.md`](./PRIVACY.md): what the site collects and for how long. Visitors
  see the same notice at `/privacy`. The footer links to it, and short notices sit
  under the chat box and the contact form.
- SEO: the home page has a descriptive title and meta description, a canonical
  URL, Open Graph tags, and `ProfilePage`/`Person` JSON-LD with LinkedIn and
  GitHub links, so search engines can show a rich result for the name.
- [Wiki](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/wiki): the source
  pages are in [`wiki/`](./wiki).
