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
- **Limits:** 5 questions per visitor session, 50 model calls per day site-wide
  (resets at 12:00 AM IST).

The [README](https://github.com/PriyojitComputerVision/priyojit-chakraborty-ai-engineer#readme) is the
full reference. This wiki explains how the parts fit together.
