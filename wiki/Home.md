# Priyojit Chakraborty — Senior AI Engineer — project wiki

This project is Priyojit Chakraborty's resume site with a resume-grounded AI
assistant. Visitors read the resume, download the PDF, browse certificates, send
a message, and ask questions that are answered only from the resume, with page
citations.

![Home page](https://raw.githubusercontent.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer/main/docs/images/ui-home.png)

| Page | What it covers |
| --- | --- |
| [Architecture](Architecture) | Components, request flow, data stores |
| [Local Setup](Local-Setup) | Run it on your machine |
| [Deployment on Render](Deployment-on-Render) | GitHub → CI → CD (deploy hook) → Render, secrets, 512 MB limits |
| [Admin Panel](Admin-Panel) | Messages, resume replacement, certificate approval |
| [Assistant Behaviour](Assistant-Behaviour) | What it answers, refuses and defers; limits |
| [Security](Security) | Guardrails, RBAC/ABAC, SQL guard, crawlers, CORS |
| [Evaluation and Drift](Evaluation-and-Drift) | Golden datasets, Precision@5/Recall@5/MRR, drift verdict |
| [Operations and Troubleshooting](Operations-and-Troubleshooting) | Common problems and fixes |

## At a glance

- **Stack:** FastAPI, LangChain `create_agent`, LangGraph, OpenRouter (free
  Nemotron chat and embedding models), PostgreSQL + pgvector on Neon, Neon
  S3-compatible storage.
- **Hosting:** Render free web service (512 MB), deployed from `main` by the
  GitHub Actions CD workflow once CI passes.
- **Limits:** 10 questions per visitor session (refusals are free), 150
  OpenRouter calls per day site-wide across three keys (refills 00:00 UTC, 5:30 AM
  IST), stored in Postgres so deploys don't reset it; sessions end after 15
  minutes idle.
- **Assistant:** an animated cartoon agent (male or female) that thinks, talks,
  reads answers aloud, splits multi-part questions, and is started by a traffic
  policeman "agent harness". A postman delivers queued questions, a fever shows
  failures, and an "agent family" door (with a nightly 🏆 Agent Awards show at 10 PM IST, see
  [Assistant behaviour](Assistant-Behaviour#the-agent-awards)) introduces the whole team (17 members: Priyojit,
  the Admin agent as manager below him, then the rest, including Tilly the
  visitor counter, who reports how many people have visited; the same count is
  shown under the hero and in the footer; and Felix and Fern, the feedback agents),
  with a bouncer guarding it while the chat is busy or closed for the day.
- **Voice input:** a mic button in the chat (English only; Chrome, Edge and
  Safari) using the browser's own speech recognition. Echo, the news reporter,
  snaps an arrival photo, writes the question down as the visitor speaks, shows
  his note after the pause and waits for Enter or Send (Enter also sends while
  still speaking), then hands it to the postman; without microphone permission the mic is switched
  off and Echo explains how to allow it.
- **Admin panel:** the Admin agent (manager) keeps the sign-in door with Bruno
  the bouncer, welcomes the admin back with a banner, and acts out each admin
  action; today's LLM calls show a green / yellow / red light. See
  [Admin panel](Admin-Panel).
- **Text settings:** "Aa" in the header sets the page size and the font style;
  the chat has its own text size and Aa. Max (magnifying glass) and Mini
  (shrink light) act out every zoom, Stella the font stylist every style change.
  See [Assistant behaviour](Assistant-Behaviour).

The [README](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer#readme) is the
full reference. This wiki explains how the parts fit together.
