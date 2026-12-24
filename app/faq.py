import difflib
import re
from collections.abc import Iterable
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FAQItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    answer: str
    aliases: tuple[str, ...] = ()
    # Resume pages backing the answer. Empty for details Priyojit shared that
    # are not in the resume (profile notes); those answers carry no citations.
    source_pages: tuple[int, ...] = ()
    # Optional regex (matched against the normalized question) for rephrasings.
    pattern: str = ""
    # Whether the answer's words join the spelling-correction vocabulary. Long
    # skill notes leave theirs out, so ordinary words in questions ("rust",
    # "grade", "core") are not "corrected" into words from those answers.
    answer_vocabulary: bool = True

    @property
    def from_resume(self) -> bool:
        return bool(self.source_pages)


# Details Priyojit shared beyond the resume. Not citable to a resume page.
PROFILE_FAQ = FAQItem(
    question="What does Priyojit bring beyond the resume?",
    answer=(
        "Beyond the resume, here is what Priyojit brings:\n\n"
        "- **Forward Deployed Engineer mindset:** works close to the real "
        "problem and turns it into a working AI solution quickly, then takes "
        "it to production.\n"
        "- **Rapid AI solution building:** quickly prototypes and ships "
        "solutions with AI, from idea to a usable product.\n"
        "- **Tech lead and team management:** 1.5 years as a tech lead "
        "managing teams of 7+, with an understanding of agile methodologies, "
        "sprint planning and the RFP/RFQ process.\n"
        "- **End-to-end ownership:** manages end-to-end pipelines and the "
        "teams that build them.\n"
        "- **Integration layers:** strong understanding of how AI systems "
        "connect to the rest of the stack, including MCP, A2A, APIs and tool "
        "integrations.\n"
        "- **Always building:** regularly creates self-driven projects for "
        "his own growth, including CI/CD pipelines and cyber security "
        "practices (this website is one of them).\n\n"
        "*These details were shared by Priyojit and go beyond what the "
        "resume covers.*"
    ),
    aliases=(
        "beyond the resume",
        "what else should i know about priyojit",
        "anything beyond the resume",
        "what are his strengths",
    ),
    pattern=(
        r"\b(forward deployed|fde|f d e|beyond (the|his) (resume|cv)|"
        r"(self|side|personal|own) projects?|integration layers?|"
        r"end to end (pipelines?|ownership)|manag\w* pipelines?)\b"
    ),
)

LEADERSHIP_FAQ = FAQItem(
    question="What tech lead and team management experience does Priyojit "
    "have?",
    answer=(
        "Priyojit has **1.5 years of tech lead and people-management "
        "experience**:\n\n"
        "- **Team leadership:** has led and managed teams of **7 or more "
        "members** as a tech lead.\n"
        "- **Agile delivery:** good understanding of agile methodologies and "
        "sprint planning.\n"
        "- **RFP and RFQ:** understands the RFP and RFQ process.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    aliases=(
        "leadership experience",
        "has he led a team",
        "does he have management experience",
        "is he a tech lead",
    ),
    pattern=(
        r"\b(tech(nical)? lead\w*|team lead\w*|leadership|people "
        r"manag\w*|(lead|led|leads|leading|manag\w*) (a |the |his "
        r")?(team|teams|people|engineers)|team size|how (big|large) (is|was) "
        r"(his|the) team|agile|scrum|sprints?|sprint planning|rfp (and|or) "
        r"rfq (process|experience|understanding))\b"
    ),
)

NOTICE_PERIOD_FAQ = FAQItem(
    question="What is Priyojit's notice period?",
    answer=(
        "Priyojit's notice period is **60 days**, and it is **negotiable**. "
        "For salary and other details, please connect with him directly "
        "using the contact form on this page or on "
        "[LinkedIn]"
        "(https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/)."
        "\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    aliases=("notice period",),
    pattern=(
        r"\b(notice period|serving notice|available to join|when can "
        r"(he|you|priyojit) (join|start)|joining (date|time)|how soon can "
        r"(he|you|priyojit) (join|start)|earliest (joining|start) date)\b"
    ),
)

# The same nine domains as the "Domains worked on" cards on the home page (a
# test keeps them in step). Finance and the security domains are not in the
# resume, so without this the assistant could only say the resume doesn't
# mention them.
DOMAINS_FAQ = FAQItem(
    question="Which domains and industries has Priyojit worked in?",
    answer=(
        "Priyojit has worked across these domains:\n\n"
        "- **Construction & infrastructure:** project schedule analysis, "
        "critical-path insight and contractor progress through an AI "
        "planning assistant.\n"
        "- **Engineering & SDLC:** agent-assisted workflows connecting "
        "epics, stories, implementation, testing and documentation.\n"
        "- **Bids & document intelligence:** RFP and RFQ analysis that helps "
        "teams surface requirements and prepare responses faster.\n"
        "- **Oil, gas & computer vision:** real-time furnace-flame detection "
        "supporting combustion tuning and operational efficiency.\n"
        "- **Knowledge & product intelligence:** enterprise knowledge chat "
        "and product or SKU information extraction.\n"
        "- **Financial services:** AI and document intelligence applied to "
        "financial workflows and data.\n"
        "- **AI red teaming:** adversarial testing of LLMs and agents for "
        "jailbreaks, prompt injection and guardrail bypasses.\n"
        "- **Cyber security:** secure-by-design systems with guardrails, "
        "RBAC/ABAC, sandboxed agents, egress control and hardened CI/CD.\n"
        "- **Web penetration testing:** testing web applications for "
        "vulnerabilities such as injection, broken access control and "
        "misconfiguration; he also built **pentest-agent**, an open-source "
        "scanner agent on PyPI (11k downloads) that maps findings to OWASP "
        "ASVS 5.0.\n\n"
        "*Shared by Priyojit; finance, red teaming, cyber security and web "
        "penetration testing go beyond what the resume covers.*"
    ),
    aliases=(
        "what domains has he worked in",
        "which domains has he worked in",
        "what industries has he worked in",
        "domains worked on",
        "domain experience",
        "has he worked in construction",
        "built environment",
        "oil and gas",
        "petroleum industry",
        "procurement",
        "tenders and bids",
        "vulnerability assessment",
        "application security",
        "adversarial testing",
    ),
    pattern=(
        r"\b(domains?|(which|what) (industr(y|ies)|sectors?) "
        r"(has|have|did|does|do)\b|"
        r"(in|across) (which|what) (industr(y|ies)|sectors?)|"
        r"industr(y|ies) (experience|exposure|background)|verticals?|"
        # "finance" on its own, but not money talk about Priyojit himself.
        r"financ(e|es|ial|ially)\b(?! (expectations?|package|details|"
        r"situation|status|goals?|planning|needs|requirements?|condition))|"
        r"fintech|banking|red ?team\w*|cyber ?security|cybersec|infosec|(?"
        r"<!agent for )penetration test\w*\b(?! agent)|pen ?test\w*\b(?! "
        r"agent)|ethical hack\w*|vulnerabilit(y|ies) "
        r"(assessments?|testing|scanning)|vapt|owasp(?! "
        r"asvs)|appsec|(web|application|app|web app) security(?! "
        r"scanner)|adversarial (testing|attacks?)|jailbreak\w* "
        r"testing|prompt injection testing|"
        # The resume domains, asked as industries; project questions ("the SDLC
        # accelerator", "computer vision") still go to the cited resume
        # answers.
        r"construction|built environment|infrastructure "
        r"(domain|sector|industry|projects?)|oil (and |& "
        r")?(gas|gaz)|petroleum|energy (sector|industry)|procurement|"
        r"tenders?|bids?|bidding|(software delivery|knowledge "
        r"management|product intelligence) (domain|sector)|\w+ "
        r"(sector|industry)$)\b"
    ),
)

# Not in the resume; shown as a card in "Selected work" on the home page, with
# its PyPI downloads badge. Listed last in FAQS (so the earlier [P#] note ids
# stay the same); DOMAINS_FAQ's pattern leaves "pentest agent", "owasp asvs",
# "web security scanner" and "agent for penetration testing" to this one.
PENTEST_AGENT_FAQ = FAQItem(
    question="What is pentest-agent, Priyojit's open-source security scanner?",
    answer=(
        "**pentest-agent** (ScopeGuard) is Priyojit's open-source Python "
        "package on PyPI (`pip install pentest-agent`, Apache-2.0): an "
        "autonomous, guard-railed web security scanner agent, for use only "
        "against targets you own or are authorized to test. It has **11k "
        "downloads** on PyPI.\n\n"
        "- **How it works:** a LangGraph pipeline (recon, authentication, "
        "code check, probe planning, probes, report) with Groq or OpenRouter "
        "as the LLM. Scanning is pure Python (DAST and SAST) in a "
        "Docker-free sandbox, with human-in-the-loop pauses for scope, "
        "sign-in (SSO/MFA) and code upload.\n"
        "- **Framework:** every finding is mapped to the **OWASP ASVS 5.0** "
        "requirements it fails. ASVS 5.0 was chosen because it brings "
        "several frameworks together in one verification standard (it lines "
        "up with the OWASP Top 10, WSTG and Proactive Controls, and with "
        "NIST and CIS controls).\n"
        "- **Output:** reports in HTML, PDF, DOCX, Markdown and JSON with an "
        "A–F risk grade and a tamper-evident audit log; it can also run as "
        "an MCP server or an A2A agent.\n"
        "- **In progress:** a coding agent for penetration testing is being "
        "added. It is built on freemium LLMs, so progress on that part is "
        "slow so far.\n\n"
        "*Shared by Priyojit; pentest-agent is not part of the resume.*"
    ),
    aliases=(
        "what is pentest agent",
        "tell me about pentest agent",
        "what is scopeguard",
        "does he have a pypi package",
        "does he have an open source project",
        "has he published a python package",
        "which security framework does pentest agent use",
        "does he know owasp asvs",
        "how many downloads does pentest agent have",
        "how many downloads does his scanner agent have",
        "how popular is his pypi package",
    ),
    pattern=(
        r"\b(pen ?test(ing)? agent|scope ?guard|scanner ?agent|"
        r"(security|vulnerability|web|dast|sast) scanner|asvs|"
        r"(pypi|pip|python|open ?source) "
        r"(package|library|project|tool)s?|pypi|"
        r"pip install|coding agent for pen\w*|penetration (testing )?agent)\b"
    ),
)


# Not in the resume; shown as a skill chip on the home page.
FOUNDRY_FAQ = FAQItem(
    question="Does Priyojit know Microsoft Foundry (Azure AI Foundry)?",
    answer=(
        "Yes. Priyojit has working knowledge of **Microsoft Foundry** "
        "(formerly Azure AI Foundry), Microsoft's platform for building, "
        "evaluating and deploying AI models and agents on Azure. It builds "
        "on his Azure work with Azure OpenAI, Azure AI Search and AKS, and "
        "he holds the Microsoft Azure AI Apps & Agents Developer "
        "certification.\n\n"
        "*Shared by Priyojit; Microsoft Foundry is not part of the resume.*"
    ),
    aliases=(
        "does he know microsoft foundry",
        "does he know azure ai foundry",
        "microsoft ai foundry",
        "azure ai foundry",
    ),
    pattern=r"\b(foundry|ai studio|azure ai agent service|foundry agent "
    r"service)\b",
)

# Not in the resume. The "On this website" bullet describes this project's own
# evaluation (app.evaluation, scripts/evaluate_golden.py).
EVALUATION_METRICS_FAQ = FAQItem(
    question="How does Priyojit evaluate RAG systems (MRR, Precision@K, "
    "Recall@K, faithfulness)?",
    answer=(
        "Priyojit evaluates RAG systems at two levels: **retrieval** (did "
        "the right passages come back?) and **generation** (is the answer "
        "true to them?).\n\n"
        "- **Precision@K:** of the top K retrieved passages, the share that "
        "are relevant. High precision means few irrelevant passages in the "
        "model's context.\n"
        "- **Recall@K:** of all the relevant passages, the share found in "
        "the top K. High recall means the evidence the answer needs was not "
        "missed.\n"
        "- **MRR (Mean Reciprocal Rank):** for each query, 1 divided by the "
        "rank of the first relevant passage (1 if first, 0.5 if second, 0 if "
        "none), averaged over all queries. It rewards putting the right "
        "passage at the top.\n"
        "- **Context relevancy:** how much of the retrieved context actually "
        "bears on the question. Irrelevant context wastes tokens and can "
        "mislead the model.\n"
        "- **Faithfulness:** every claim in the answer can be inferred from "
        "the retrieved context. An answer can be correct yet unfaithful if "
        "it relies on the model's own knowledge instead of the sources.\n"
        "- **Groundedness:** the answer is anchored in the source evidence, "
        "each claim traceable to a cited passage, with nothing hallucinated. "
        "Close to faithfulness, with the emphasis on traceability to "
        "sources. "
        "For example, measured with RAGAS or DeepEval metrics and "
        "LLM-as-judge evaluators on LangSmith datasets.\n"
        "- **On this website:** a golden dataset measures Precision@K, "
        "Recall@K and MRR for both the vector search and the hybrid search "
        "(vector and keyword rankings fused with Reciprocal Rank Fusion), "
        "and an LLM judge rates groundedness, relevance, correctness and "
        "citation quality. Every answer must cite the resume passages it "
        "uses.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    aliases=(
        "rag evaluation",
        "rag evaluation metrics",
        "retrieval metrics",
        "how does he evaluate rag",
        "how do you evaluate rag",
        "what is mrr",
        "what is faithfulness",
        "what is groundedness",
    ),
    pattern=(
        r"\b(mrr|mean reciprocal rank|reciprocal rank|precision ?(at "
        r")?k|recall ?(at )?k|p ?k|r ?k|context "
        r"(relevan\w*|precision|recall)|faithful\w*|grounded\w*|(rag|"
        r"retrieval|llm|answer) (evaluation|eval|metrics?|quality)|"
        r"evaluat\w* (a |the |his |your )?(rag|retrieval|llm)\w*|ragas)\b"
    ),
)


# The skill notes below answer questions about Priyojit ("does he know Kafka?",
# "his system design skills"), not general lessons: "explain how transformers
# work" or "what is Kafka?" stay out of scope for the agent to decline.
ABOUT_HIM_ONLY = (
    r"^(?!.*\b(explain|define|definition|teach|tutorial|meaning of)\b)"
    r"(?!(what|how|why|when) (is|are|does|do|did|was|were) "
    r"(?!he\b|his\b|priyojit)).*"
)

# Questions naming ClickHouse ("backpressure in ClickHouse", "ClickHouse from
# Kafka") go to the data engineering note, not the system design or cloud
# notes.
NOT_CLICKHOUSE = r"^(?!.*\bclick ?house\b)"

# Not in the resume; shown as the "Model serving, fine-tuning & MLOps" skill
# group on the home page.
MODEL_SERVING_FAQ = FAQItem(
    question="Does Priyojit know LLM serving, fine-tuning and MLOps (vLLM, "
    "SGLang, LoRA, QLoRA, KV caching, GPUs)?",
    answer=(
        "Yes. Beyond calling hosted models, Priyojit works on **self-hosted "
        "LLM serving**, **parameter-efficient fine-tuning** and "
        "**MLOps**:\n\n"
        "- **Model serving with vLLM and SGLang:** serving open models "
        "behind OpenAI-compatible endpoints, with continuous batching, and "
        "choosing between the two for the workload (vLLM's PagedAttention "
        "for high-throughput serving, SGLang's RadixAttention prefix caching "
        "for agentic and multi-turn traffic).\n"
        "- **Fine-tuning with LoRA and QLoRA:** adapting models with "
        "low-rank adapters, and QLoRA's 4-bit quantised base model to "
        "fine-tune large models on a single GPU; serving several LoRA "
        "adapters on one base model. "
        "For example, Hugging Face PEFT and TRL with bitsandbytes, and "
        "vLLM's multi-LoRA serving.\n"
        "- **KV caching:** how the key-value cache drives memory use and "
        "latency (it grows with context length and concurrent requests), and "
        "using paged KV memory, prefix caching and quantisation to fit more "
        "requests per GPU.\n"
        "- **Choosing the GPU for an LLM:** sizing GPU memory for the model "
        "weights, precision and KV cache, and picking the GPU type and count "
        "(with tensor parallelism when one GPU is not enough).\n"
        "- **Deployment on Kubernetes GPU clusters:** deploying vLLM and "
        "SGLang servers on **NVIDIA A100** nodes in Kubernetes, with GPU "
        "scheduling, autoscaling and health checks. "
        "For example, the NVIDIA GPU Operator, KEDA or the Horizontal Pod "
        "Autoscaler, and Helm charts for the vLLM servers.\n"
        "- **MLOps:** taking models through their lifecycle in production: "
        "versioning models, adapters and data, automated CI/CD for training "
        "and deployment, evaluation before release, and monitoring quality, "
        "drift, latency and cost once live. "
        "For example, MLflow for experiment tracking and the model "
        "registry, GitHub Actions for CI/CD, and Prometheus and Grafana for "
        "monitoring.\n\n"
        "*Shared by Priyojit; LLM serving, fine-tuning and MLOps are not "
        "part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he know vllm",
        "does he know sglang",
        "model serving",
        "llm serving",
        "has he fine tuned llms",
        "lora and qlora",
        "kv caching",
        "a100 deployment",
        "does he know mlops",
        "mlops experience",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(vllm|v llm|sglang|sg lang|lora|qlora|q lora|peft|kv "
        r"?cach\w*|key value cach\w*|paged ?attention|radix "
        r"?attention|prefix cach\w*|continuous "
        r"batching|(model|llm|llms|inference) (serving|servers?|hosting|"
        r"deployment)|serv\w* (open )?(llms?|models?)|self ?host\w*|fine "
        r"?tun\w*|finetun\w*|tensor parallel\w*|a100s?|h100s?|gpus?|gpu "
        r"(clusters?|nodes?|sizing|selection)|nvidia|triton inference|tgi|ml "
        r"?ops|llm ?ops|machine learning operations|model "
        r"(lifecycle|registry|versioning|monitoring))\b"
    ),
)

# Not in the resume; shown as the "Model internals" skill group on the home
# page.
MODEL_INTERNALS_FAQ = FAQItem(
    question="How well does Priyojit understand Transformers, quantization, "
    "rankers, LoRA internals and SFT, PPO and RLHF?",
    answer=(
        "Priyojit has an **in-depth understanding of how the models work**, "
        "not only how to call them:\n\n"
        "- **Transformers:** tokens and embeddings, positional encoding "
        "(including RoPE), scaled dot-product self-attention and multi-head "
        "attention, the feed-forward layers, residual connections and layer "
        "normalisation; encoder, decoder and encoder-decoder models; causal "
        "masking; why attention cost grows with the square of the context "
        "length, and how the KV cache and FlashAttention address it.\n"
        "- **Quantization:** trading precision for memory and speed "
        "(FP16/BF16, INT8, 4-bit NF4, GPTQ, AWQ), and measuring the quality "
        "cost before serving a quantized model. "
        "For example, bitsandbytes for INT8 and NF4, and llm-compressor for "
        "GPTQ and AWQ checkpoints served by vLLM.\n"
        "- **Freezing layers:** keeping the base model frozen and training "
        "only adapters or chosen layers. With LoRA, the **bias** setting "
        "decides which biases train: **none** (the usual choice: no biases "
        "train, so the adapter stays small and independent of the base "
        "model), **all**, or **lora_only**. "
        "For example, Hugging Face PEFT's LoraConfig, with bias set to none "
        "and target_modules choosing the attention projections.\n"
        "- **Scaling:** LoRA's scaling factor (alpha divided by the rank r) "
        "sets how strongly the adapter changes the base model, so the rank "
        "and alpha are tuned together; and scaling serving out across GPUs "
        "and replicas as traffic grows.\n"
        "- **Post-training and alignment:** **SFT** (supervised fine-tuning "
        "on instruction and answer examples), then **RLHF**: a reward model "
        "trained on human preference comparisons, and **PPO** (Proximal "
        "Policy Optimization) to optimise the model against that reward, "
        "with a KL penalty that keeps it close to the SFT model. "
        "For example, Hugging Face TRL's SFTTrainer and PPOTrainer, with "
        "PEFT adapters.\n"
        "- **Rankers:** retrieval with bi-encoders (fast embedding search) "
        "followed by **cross-encoder rerankers** that score each query and "
        "passage together for precision, plus fusing keyword and vector "
        "rankings with Reciprocal Rank Fusion. "
        "For example, sentence-transformers bi-encoders, BGE or Cohere "
        "rerankers, and hybrid search in OpenSearch or Azure AI Search.\n\n"
        "*Shared by Priyojit; these details are not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he understand transformers",
        "transformer architecture",
        "does he know quantization",
        "does he know rankers",
        "does he know rlhf",
        "sft ppo and rlhf",
        "lora bias",
        "freezing layers",
    ),
    pattern=(
        ABOUT_HIM_ONLY + r"\b(transformers?|self ?attention|attention "
        r"(mechanism|heads?|layers?)|multi ?head|positional "
        r"(encodings?|embeddings?)|rope|rotary|flash ?attention|layer "
        r"?norm\w*|encoder decoder|decoder only|causal "
        r"mask\w*|quanti[sz]\w*|int8|int4|4 ?bit|8 "
        r"?bit|nf4|gptq|awq|bf16|fp16|freez\w*|frozen "
        r"(layers?|weights?|base)|lora (bias|alpha|rank|scaling)|bias "
        r"(none|all|lora only)|scaling factor|rankers?|ranking models?|cross "
        r"?encoders?|bi ?encoders?|sft|supervised fine ?tun\w*|ppo|proximal "
        r"policy\w*|rlhf|reinforcement learning (from|with) human "
        r"feedback|reward models?|post ?training|preference "
        r"(tuning|optimi[sz]ation|data))\b"
    ),
)

# Not in the resume; shown as the "System design & customers" skill group on
# the home page.
SYSTEM_DESIGN_FAQ = FAQItem(
    question="Does Priyojit know system design?",
    answer=(
        "Yes. Priyojit has a solid understanding of **system design**, which "
        "he applies to AI systems end to end:\n\n"
        "- **Foundations:** scalability (horizontal and vertical), load "
        "balancing, caching, databases and data modelling, consistency and "
        "availability trade-offs, and fault tolerance with retries, timeouts "
        "and circuit breakers. "
        "For example, NGINX or cloud load balancers, Redis for caching, "
        "PostgreSQL, and tenacity for retries with backoff.\n"
        "- **Distributed and event-driven design:** APIs and microservices, "
        "message queues and event streaming for long-running work, rate "
        "limiting and back-pressure. "
        "For example, FastAPI services, Kafka, SQS or Service Bus queues, "
        "and Celery workers for background jobs.\n"
        "- **AI system design:** RAG and agent architectures, model gateways "
        "and fallbacks, semantic caching, guardrails and access control, "
        "observability and evaluation, and keeping latency and LLM cost "
        "under control at scale. "
        "For example, LiteLLM as the model gateway with fallbacks, Redis "
        "for semantic caching, NeMo Guardrails, and OpenTelemetry with "
        "LangSmith for tracing.\n"
        "- **On this website:** a small example of the same thinking: hybrid "
        "retrieval, a queue in front of the agents, a key pool with daily "
        "limits, load shedding, an AST-checked SQL guard and RBAC/ABAC.\n\n"
        "*Shared by Priyojit; system design is not a separate part of the "
        "resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he know system design",
        "system design experience",
        "can he design scalable systems",
        "architecture skills",
    ),
    pattern=(
        NOT_CLICKHOUSE
        + ABOUT_HIM_ONLY
        + r"\b(system design|design\w* (a |the "
        r")?(scalable|distributed|large scale) "
        r"(systems?|architectures?)|distributed systems?|scalab\w*|high "
        r"availability|load balanc\w*|fault toleran\w*|circuit breakers?|cap "
        r"theorem|microservices?|(software|solution|system) "
        r"architect\w*|caching strateg\w*|rate limit\w*|back ?pressure|event "
        r"driven)\b"
    ),
)

CUSTOMER_FAQ = FAQItem(
    question="How does Priyojit handle customer engagement and customer "
    "satisfaction?",
    answer=(
        "Priyojit works close to the customer, in a Forward Deployed "
        "Engineer style:\n\n"
        "- **Customer engagement:** understanding the customer's real "
        "problem and success measures first, working with business and "
        "technical stakeholders, running workshops and demos, and turning "
        "feedback into the next iteration.\n"
        "- **Customer satisfaction:** setting clear expectations on scope, "
        "timelines and what AI can and cannot do, sharing progress "
        "regularly, delivering early working versions, and measuring success "
        "by adoption and outcomes, not only by delivery.\n"
        "- **Trust:** being transparent about risks and trade-offs, and "
        "building AI that is secure, explainable (answers with sources) and "
        "reliable in production.\n"
        "- **Bids and pre-sales:** understanding the RFP/RFQ process and "
        "shaping solutions with the customer.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "customer engagement",
        "customer satisfaction",
        "is he client facing",
        "stakeholder management",
        "how does he work with customers",
        "how does he work with clients",
    ),
    pattern=(
        ABOUT_HIM_ONLY + r"\b((customer|client)s? "
        r"(satisfaction|engagement|facing|success|relationships?|"
        r"communication|management|handling|interactions?|experience)|"
        r"(work|works|working|deal|deals|dealing) with "
        r"(customers?|clients?|stakeholders?)|"
        r"stakeholders? (management|engagement|communication)|csat|nps|"
        r"customer (centric|focus\w*|obsess\w*)|client side|pre ?sales)\b"
    ),
)

# Not in the resume; shown as the "AI safety & data quality" skill group on the
# home page, so "AI safety" and "data quality" questions land here too. Plain
# "sandboxed agents" and guardrails questions stay with the cited resume answer
# on deployment.
SAFETY_DATA_FAQ = FAQItem(
    question="What does Priyojit know about AI safety and data quality "
    "(sandboxed code interpreters, malicious content detection, duplicate "
    "detection)?",
    answer=(
        "Priyojit has working knowledge of keeping AI systems safe and their "
        "data clean. It builds on the pre- and post-guardrails, RBAC/ABAC and "
        "sandboxed agents with egress control that his resume lists:\n\n"
        "- **Sandboxed code interpreters:** letting agents run model-written "
        "code only in isolated sandboxes (containers or microVMs) with no "
        "secrets, limited CPU, memory and time, a read-only or temporary "
        "file system, and network egress blocked or allow-listed, then "
        "passing back only the results. "
        "For example, E2B sandboxes, Firecracker microVMs or gVisor, or "
        "Docker with seccomp and no network.\n"
        "- **Malicious content detection:** screening prompts, uploaded "
        "files and retrieved documents for prompt injection, jailbreaks, "
        "harmful or toxic content and malicious links or code, with "
        "classifiers and rules before and after the model, and blocking or "
        "flagging what fails. "
        "For example, Llama Guard, Azure AI Content Safety with Prompt "
        "Shields, and NeMo Guardrails.\n"
        "- **Duplicate detection:** finding exact duplicates with content "
        "hashes and near duplicates with MinHash/LSH or embedding "
        "similarity, so documents, chunks and records are not indexed, "
        "answered or counted twice. "
        "For example, SHA-256 content hashes, datasketch for MinHash LSH, "
        "and pgvector or FAISS for embedding similarity.\n\n"
        "*Shared by Priyojit; these details are not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "code interpreter",
        "sandboxed code interpreters",
        "malicious content detection",
        "duplicate detection",
        "deduplication",
        "ai safety",
        "does he know ai safety",
        "ai safety and data quality",
        "data quality",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b((ai|llm|agent|model) safety|safety of (ai|llms?|agents?)|"
        r"safe (ai|llms?|agents?)|data quality|clean data|"
        r"code (interpreters?|execution|sandbox\w*)|sandbox\w* "
        r"(code|python|execution|interpreters?|environments?)|interpreters?|"
        r"e2b|malicious (content|files?|prompts?|code|links?|urls?|inputs?)|"
        r"malware|content (moderation|safety|filter\w*)|harmful "
        r"content|toxic\w*|duplicat\w*|dedup\w*|de duplicat\w*|near "
        r"duplicates?|minhash|simhash)\b"
    ),
)

# Not in the resume; shown as the "Cloud messaging & security" skill group on
# the home page.
CLOUD_SERVICES_FAQ = FAQItem(
    question="Does Priyojit know SQS, Azure Service Bus, Pub/Sub, Kafka, "
    "Key Vault, KMS, IAM and CDNs?",
    answer=(
        "Yes. Priyojit has **working knowledge** of the cloud services "
        "around AI systems:\n\n"
        "- **Messaging and event streaming:** **AWS SQS**, **Azure Service "
        "Bus**, **Google Cloud Pub/Sub** and **Apache Kafka**, for queues, "
        "events and decoupling long-running AI and agent workloads from the "
        "services that call them.\n"
        "- **Apache Kafka in depth:** topics split into partitions, with "
        "message keys keeping related events in order on one partition; "
        "consumer groups that share the partitions and scale out, with "
        "committed offsets and consumer lag watched as the health signal; "
        "at-least-once delivery with idempotent consumers, or exactly-once "
        "with idempotent producers and transactions; retries and dead "
        "letter topics for messages that keep failing; retention and log "
        "compaction; schemas kept compatible with a schema registry; and "
        "backpressure handled by pausing consumers, bounded batches and "
        "scaling the consumer group, not by dropping messages. For example, "
        "Kafka on Confluent Cloud or Amazon MSK, the confluent-kafka Python "
        "client, Confluent Schema Registry with Avro or JSON Schema, and "
        "consumer lag tracked in Prometheus and Grafana.\n"
        "- **Secrets and keys:** **Azure Key Vault** and **AWS KMS**, for "
        "storing secrets and API keys and managing encryption keys instead "
        "of keeping them in code.\n"
        "- **Identity and access:** cloud **IAM**, with least-privilege "
        "roles and policies for services and agents, alongside the RBAC/ABAC "
        "he builds into AI systems. "
        "For example, AWS IAM roles, Azure managed identities with Azure "
        "RBAC, and Google Cloud service accounts.\n"
        "- **CDN:** content delivery networks for serving static content and "
        "front ends fast and close to users. "
        "For example, Amazon CloudFront, Azure Front Door or Cloudflare.\n\n"
        "*Shared by Priyojit; these services are not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he know kafka",
        "kafka experience",
        "kafka consumer groups",
        "does he know sqs",
        "message queues",
        "messaging services",
        "does he know key vault",
        "does he know iam",
        "cloud services",
    ),
    pattern=(
        NOT_CLICKHOUSE
        + ABOUT_HIM_ONLY
        + r"\b(sqs|simple queue service|service ?bus|pub ?sub|kafka|"
        r"consumer (groups?|lag)|kafka (topics?|partitions?)|exactly "
        r"once|dead letter (queues?|topics?)|schema registry|log "
        r"compaction|event "
        r"(streaming|hubs?)|message (queues?|queuing|queueing|brokers?|bus)|"
        r"messaging (services?|systems?)|key ?vault|kms|key "
        r"management|secrets? (management|manager)|iam|identity (and|&) "
        r"access|cdns?|content delivery|cloud ?front|front ?door)\b"
    ),
)

# Not in the resume (only the Databricks Generative AI Fundamentals certificate
# is); shown as the "Databricks & lakehouse AI" skill group on the home page.
DATABRICKS_FAQ = FAQItem(
    question="Does Priyojit know Databricks (Unity Catalog, Volumes, Jobs, "
    "Delta tables, ai_parse_document, ai_query, Vector Search, Lakebase)?",
    answer=(
        "Yes. Priyojit has working knowledge of building AI systems on the "
        "**Databricks** lakehouse:\n\n"
        "- **Unity Catalog:** governing data and AI assets in one place "
        "(catalog.schema.object), with access control and lineage; "
        "**registering models in Unity Catalog** with versions and aliases "
        "(for example a champion alias) for promotion between environments; "
        "and **Unity Catalog Volumes** for files such as PDFs and images "
        "(paths under /Volumes/...).\n"
        "- **Databricks Jobs:** scheduled or triggered multi-task workflows "
        "for ingestion, document parsing, embedding, index sync and "
        "evaluation, with retries and dependencies between tasks.\n"
        "- **Delta tables:** ACID tables with schema enforcement, MERGE "
        "upserts, time travel and Change Data Feed, as the source of truth "
        "for parsed documents, chunks and results.\n"
        "- **ai_parse_document:** the SQL AI function that turns PDFs and "
        "images in a Volume into structured text and layout, ready for "
        "chunking.\n"
        "- **ai_query:** calling a model serving endpoint from SQL or "
        "PySpark over whole tables, for batch extraction, classification, "
        "summarisation and embeddings.\n"
        "- **Databricks Vector Search:** Delta Sync indexes that stay in step "
        "with a Delta table through Change Data Feed, with managed or "
        "self-managed embeddings, metadata filters and hybrid "
        "(keyword and vector) search.\n"
        "- **Lakebase:** Databricks' managed Postgres for low-latency "
        "application data next to the lakehouse: agent state, memory and "
        "chat history, and tables synced from Delta for serving.\n"
        "- **Durable agent server:** serving agents from a server whose run "
        "state is checkpointed (for example in Lakebase), so long-running "
        "agent runs survive restarts and failures and resume where they "
        "stopped instead of starting over. For example, LangGraph's durable "
        "execution with a Postgres checkpointer on Lakebase, served from "
        "LangGraph's Agent Server or from Databricks Apps.\n"
        "- **End to end:** documents land in a Volume, a Job parses them with "
        "ai_parse_document into Delta tables and enriches them with "
        "ai_query, a Vector Search index syncs from those tables, and agents "
        "answer over it with their state kept in Lakebase.\n\n"
        "He also holds the Databricks Generative AI Fundamentals "
        "certification.\n\n"
        "*Shared by Priyojit; his Databricks work is not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he know databricks",
        "databricks experience",
        "unity catalog",
        "unity catalog volumes",
        "databricks jobs",
        "delta tables",
        "databricks vector search",
        "does he know lakebase",
        "durable agent server",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(databricks|data bricks|unity catalog|uc (volumes?|models?)|"
        r"delta (tables?|lake|live tables?)|lakehouse|lake house|lakebase|"
        r"lake base|lakeflow|ai query|ai parse\w*( documents?)?|"
        r"ai parser( documents?)?|parse documents? function|mosaic ai|"
        r"vector search index\w*|durable (agents?|agent servers?|execution)|"
        r"agent servers?)\b"
    ),
)

# Not in the resume beyond "GraphRAG with Neo4j"; shown as the "Knowledge
# graphs & Text2Query" skill group on the home page. Plain "Neo4j" or
# "GraphRAG" questions stay with the cited resume answer (golden skl-03).
# Text2SQL and Text2Cypher have their own note (TEXT2QUERY_FAQ).
GRAPH_FAQ = FAQItem(
    question="Does Priyojit know graph databases, ontology-based knowledge "
    "graph creation and GraphRAG?",
    answer=(
        "Yes. Beyond using Neo4j for GraphRAG, Priyojit has working "
        "knowledge of graph databases, of building the knowledge graphs "
        "behind GraphRAG, and of letting LLMs turn questions into database "
        "queries:\n\n"
        "- **Graph databases:** **Neo4j** property graphs, with constraints, "
        "indexes and vector indexes next to the graph; and **GraphDB** as an "
        "RDF triple store for ontology-backed knowledge graphs.\n"
        "- **Ontology-based graph creation:** starting from an ontology that "
        "defines the classes, relationship types and their rules (existing "
        "or designed with the domain experts), and building the graph to "
        "it, so every node and edge has a defined type and meaning and the "
        "graph stays consistent as it grows. "
        "For example, OWL or RDFS ontologies edited in Protégé, SHACL "
        "shapes to validate the data, and Neo4j's neosemantics (n10s) to "
        "import the ontology into Neo4j.\n"
        "- **Graph creation from documents:** LLMs extract entities and "
        "relationships with structured output constrained to the ontology, "
        "entity resolution makes one real thing one node, and idempotent "
        "batch loading links each node and edge back to its source chunk. "
        "For example, neo4j-graphrag's SimpleKGPipeline or LangChain's "
        "LLMGraphTransformer.\n"
        "- **GraphRAG:** vector search to find the entry points, then graph "
        "traversal for multi-hop questions; community detection and "
        "community summaries for broad, whole-corpus questions. "
        "For example, Microsoft's GraphRAG library, or Neo4j Graph Data "
        "Science for Leiden community detection.\n"
        "- **Text2Cypher and Text2SQL:** LLMs writing the Cypher or SQL, "
        "validated and read-only before it runs; see his Text2SQL and "
        "Text2Cypher answer.\n"
        "- **Grounded answers:** returning the source passages or rows "
        "behind an answer, so it stays cited and checkable.\n\n"
        "*Shared by Priyojit; these details go beyond the resume, which "
        "lists GraphRAG with Neo4j.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he know graphdb",
        "graph db",
        "knowledge graphs",
        "graph creation",
        "knowledge graph creation",
        "has he built knowledge graphs",
        "ontology based graphs",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(graph ?db|graph dbs|ontotext|rdf|sparql|owl|triple ?stores?|"
        r"ontolog\w*|"
        r"knowledge ?graphs?|graph (creation|construction|building|"
        r"modell?ing|schemas?|data models?|extraction|traversal)|"
        r"(build\w*|creat\w*|construct\w*) (a |the )?graphs? (for|from|in|"
        r"on|with|using|based on) (rag|graph ?rag|neo4j|documents?|"
        r"ontolog\w*|an ontolog\w*)|entity (resolution|extraction|linking)|"
        r"relation\w* extraction|community (detection|summar\w*))\b"
    ),
)

# Not in the resume (questions on the resume's Agentic SDLC Accelerator still
# go to the agent for a cited answer); shown as the "Spec-driven development"
# skill group on the home page. Placed after the pentest note, so "a
# coding agent for pen testing" still reaches that note.
SPEC_DRIVEN_FAQ = FAQItem(
    question="Does Priyojit know spec-driven and data-driven development "
    "with coding agents?",
    answer=(
        "Yes. Priyojit works with **coding agents** in a **spec-driven** and "
        "**data-driven** way, so what the agents build can be checked "
        "against an agreed specification:\n\n"
        "- **Spec-driven development:** writing the specification first "
        "(the problem, requirements, acceptance criteria and constraints), "
        "then a technical plan and a breakdown into small tasks; the spec "
        "stays the source of truth, is reviewed like code, and is updated "
        "first when requirements change. For example, GitHub Spec Kit's "
        "specify, plan and tasks steps, with the spec kept as Markdown in "
        "the repository.\n"
        "- **Coding agents:** agents implement the plan task by task with "
        "project instructions, the relevant context and tools (including "
        "MCP servers), working in sandboxes with limited permissions; every "
        "change goes through tests, CI and a human review of the diff "
        "against the spec before it is merged. For example, Claude Code, "
        "GitHub Copilot's coding agent or Cursor, guided by AGENTS.md or "
        "CLAUDE.md project instructions, with GitHub Actions and pull "
        "requests as the gate.\n"
        "- **Data-driven development:** turning acceptance criteria into "
        "tests and golden evaluation datasets, so progress and regressions "
        "are measured rather than judged by eye, and production feedback "
        "and failures are added back to the datasets. "
        "For example, pytest, LangSmith datasets and evaluators, RAGAS or "
        "DeepEval, with GitHub Actions blocking merges that regress.\n"
        "- **On this website:** a golden dataset and the test suite gate "
        "every change in CI before it can be merged and deployed.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "spec driven development",
        "specification driven development",
        "does he know spec driven development",
        "does he use coding agents",
        "coding agents",
        "data driven development",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(spec\w* ?(and data )?driven ?(development|dev\w*|approach|"
        r"workflows?)?|sdd|spec (first|kit)|specs? (for|with) (coding )?"
        r"agents?|coding agents?|ai coding (agents?|assistants?|tools?)|"
        r"agentic coding|vibe coding|agents md|data ?driven "
        r"(development|dev\w*|approach)|eval\w* driven "
        r"(development|dev\w*))\b"
    ),
)

# Not in the resume; shown as the "Data engineering & dbt" skill group on the
# home page. ClickHouse backpressure has its own note (CLICKHOUSE_FAQ).
DATA_ENGINEERING_FAQ = FAQItem(
    question="Does Priyojit know dbt models (including creating them with "
    "agents and a human in the loop), data contracts and ClickHouse "
    "backpressure handling?",
    answer=(
        "Yes. Priyojit has working knowledge of the data engineering that "
        "AI systems depend on:\n\n"
        "- **dbt models:** SQL models layered into staging, intermediate and "
        "mart models, linked with `ref()` and `source()` so dbt builds them "
        "in dependency order with lineage; choosing the materialization "
        "(view, table, incremental or ephemeral), with **incremental "
        "models** and a unique key for large tables; tests (unique, "
        "not_null, relationships, accepted values), documentation and "
        "source freshness checks.\n"
        "- **dbt model creation with agents and a human in the loop:** an "
        "agent reads the source schemas, the spec and the data contract, "
        "drafts the dbt models with their YAML, tests and documentation, "
        "and compiles and runs them against a development target; the run "
        "pauses for a person to review the SQL, the lineage and the test "
        "results, approve, edit or send it back with feedback, and only "
        "approved models are merged and deployed through CI. For example, a "
        "LangGraph agent that pauses with interrupt() for the approval, dbt "
        "Core or dbt Cloud (dbt-databricks or dbt-clickhouse) for the "
        "builds, and a GitHub pull request for the review.\n"
        "- **Data contracts:** agreements between the teams that produce "
        "data and the teams that use it, covering the schema, the meaning "
        "of each field, quality rules, freshness SLAs, ownership and how "
        "changes are versioned; enforced with dbt **model contracts** "
        "(column names and types checked at build time) and checks in CI "
        "and the pipelines, so a breaking change is caught before it "
        "reaches the models, agents or dashboards that depend on the "
        "data. "
        "For example, contracts written in the Open Data Contract Standard "
        "(ODCS) as YAML, checked in CI.\n"
        "- **ClickHouse backpressure handling:** batching, buffering and "
        "safe retries so inserts never outrun ClickHouse's merges; see his "
        "ClickHouse backpressure answer.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "does he know dbt",
        "dbt models",
        "dbt model creation",
        "dbt with agents",
        "data contracts",
        "does he know data contracts",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(dbt|data build tool|(incremental|staging|mart|semantic) "
        r"models?|data contracts?|model contracts?|schema contracts?|"
        r"data engineering)\b"
    ),
)


# Not in the resume; the Text2SQL and Text2Cypher chips of the "Knowledge
# graphs & Text2Query" skill group. Its own note, so a Text2SQL question gets a
# direct answer instead of the whole graph note. Text2Cypher, not hand-written
# Cypher: "does he know Cypher" gets this note, which says so.
TEXT2QUERY_FAQ = FAQItem(
    question="Does Priyojit know Text2SQL and Text2Cypher?",
    answer=(
        "Yes. Priyojit lets LLMs turn questions into database queries, with "
        "every query checked before it runs:\n\n"
        "- **Text2Cypher:** rather than hand-writing Cypher queries, letting "
        "an LLM translate a question into Cypher from the graph schema and "
        "example queries, then validating it, keeping it read-only and "
        "retrying on errors before it runs. For example, with the "
        "neo4j-graphrag package's Text2CypherRetriever or LangChain's "
        "GraphCypherQAChain on Neo4j.\n"
        "- **Text2SQL:** for relational data, the LLM gets "
        "the relevant tables, columns and sample values, writes the SQL, "
        "and the query is parsed and checked (read-only, allowed tables, "
        "row limits) before it runs, the kind of AST-checked SQL guard this "
        "website puts in front of every statement. For example, LangChain's "
        "SQL toolkit for the schema context and sqlglot to parse and check "
        "the generated SQL.\n"
        "- **Grounded answers:** returning the rows or graph paths behind an "
        "answer, so it stays checkable.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "text2sql",
        "text2cypher",
        "text to sql",
        "does he know text2sql",
        "does he know text2cypher",
        "does he know cypher",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(cypher|text ?(2|to) ?(cypher|sql|query|queries)|nl ?(2|to) "
        r"?(sql|cypher)|natural language (2 |to )?(sql|cypher|queries|"
        r"database queries)|sql generation|generat\w* (sql|cypher))\b"
    ),
)


# Not in the resume; the ClickHouse and backpressure chips of the "Data
# engineering & dbt" skill group. Its own note, so a ClickHouse question gets a
# direct answer instead of the whole data engineering note, and it opens
# without "Yes." so it reads right for "how does he..." too. "Backpressure"
# alone stays with the system design note; with ClickHouse named it comes here
# (that note and the cloud note step aside).
CLICKHOUSE_FAQ = FAQItem(
    question="How does Priyojit handle backpressure in ClickHouse?",
    answer=(
        "Priyojit handles ClickHouse backpressure from how ClickHouse writes "
        "data: every insert creates a data part that background merges "
        'have to combine, so many small inserts lead to "too many parts" '
        "errors and throttled or rejected inserts. He keeps inserts from "
        "outrunning the merges with:\n\n"
        "- **Batching:** inserting in large batches, or with async inserts "
        "for many small writers, so ClickHouse buffers them into fewer "
        "parts. For example, async_insert with wait_for_async_insert, so a "
        "writer knows its rows were stored.\n"
        "- **Buffering:** a queue such as Kafka in front of ClickHouse, with "
        "bounded consumers that batch, so a burst waits in the queue rather "
        "than landing as thousands of small inserts. For example, the "
        "ClickHouse Kafka Connect sink or the Kafka table engine.\n"
        "- **Safe retries:** exponential backoff and jitter, with idempotent, "
        "deduplicated inserts, so a retried batch is not stored twice.\n"
        "- **Table design:** a coarse partition key, so each insert touches "
        "few partitions and creates few parts.\n"
        "- **Watching and slowing down:** tracking parts counts, merges and "
        "insert latency, and slowing producers or shedding load before "
        "ClickHouse falls behind. For example, system.parts and "
        "system.merges for monitoring.\n\n"
        "*Shared by Priyojit; not part of the resume.*"
    ),
    answer_vocabulary=False,
    aliases=(
        "clickhouse",
        "does he know clickhouse",
        "clickhouse backpressure",
        "clickhouse backpressure handling",
    ),
    pattern=(
        ABOUT_HIM_ONLY
        + r"\b(click ?house|too many parts|async inserts?|batch inserts?|"
        r"(ingestion|insert\w*|write) (backpressure|back pressure|"
        r"throttl\w*))\b"
    ),
)


# Built only from facts in the other stored answers below (all taken from the
# resume). [S1] = page 1, [S2] = page 2, matching source_pages.
RESUME_SUMMARY_FAQ = FAQItem(
    question="Can you summarize Priyojit's resume?",
    answer=(
        "Priyojit Chakraborty is a **Senior AI Engineer at EPAM Systems** "
        "with **5.5 years of experience** taking enterprise-scale AI systems "
        "from proof of concept to production, and he currently leads "
        "multiple AI initiatives [S1].\n\n"
        "- **Agentic AI:** multi-agent orchestration, tool calling, MCP "
        "servers, A2A, Agentic RAG and GraphRAG with LangChain, LangGraph "
        "and AWS Strands Agents [S1].\n"
        "- **Models and cloud:** OpenAI, Gemini, Anthropic, Llama and "
        "Mistral models on Azure OpenAI, AWS Bedrock and Vertex AI [S1].\n"
        "- **Retrieval:** Azure AI Search, OpenSearch and AlloyDB for RAG, "
        "and Neo4j for GraphRAG [S1].\n"
        "- **Computer vision:** multimodal AI with YOLO, Detectron2, "
        "Grounding DINO and CLIP [S1].\n"
        "- **Production readiness:** pre- and post-guardrails, RBAC/ABAC, "
        "Kubernetes, Docker, serverless and GitHub Actions CI/CD across "
        "Azure, AWS and GCP [S1].\n"
        "- **Recent projects:** an agentic project-planning assistant for "
        "Primavera P6, an agentic SDLC accelerator and an Agentic RFP/RFQ "
        "intelligence system [S1][S2].\n"
        "- **Background:** EPAM Systems, Accenture and Tata Consultancy "
        "Services; M.Tech in Embedded Systems from Vellore Institute of "
        "Technology [S1][S2]."
    ),
    source_pages=(1, 2),
    aliases=(
        "summarize the resume",
        "summarise the resume",
        "summarize his resume",
        "resume summary",
        "give me a summary of the resume",
        "tell me about priyojit",
        "who is priyojit",
    ),
)

RESUME_DOWNLOAD_PATH = "/api/resume/download"

# "Can I get his resume?" -> the download link first, then the summary.
RESUME_DOWNLOAD_FAQ = FAQItem(
    question="Can I download Priyojit's resume?",
    answer=(
        "Here's Priyojit's resume: [Download the resume "
        f"(PDF)]({RESUME_DOWNLOAD_PATH})\n\n"
        f"**Quick summary**\n\n{RESUME_SUMMARY_FAQ.answer}"
    ),
    source_pages=RESUME_SUMMARY_FAQ.source_pages,
    aliases=(
        "resume",
        "cv",
        "resume please",
        "resume link",
        "cv link",
        "resume pdf",
        "download resume",
        "download cv",
    ),
    pattern=(
        r"\b(?:(?:download|send|share|attach|forward|email|mail|get|give|"
        r"need|want|have|see|view|access|open|grab|find)(?: me| us)?(?: a| "
        r"the| his| your| priyojit s| priyojits)?(?: copy of(?: the| his| "
        r"your| priyojit s)?)?(?: updated| latest| current| full| pdf)? "
        r"(?:resume|cv)\b(?! summary)|(?:resume|cv) "
        r"(?:link|pdf|file|download)|link (?:to|for) (?:the |his |your "
        r"|priyojit s )?(?:resume|cv))"
    ),
)

FAQS: tuple[FAQItem, ...] = (
    RESUME_SUMMARY_FAQ,
    FAQItem(
        question="How much experience and what is Priyojit's current role?",
        answer=(
            "Priyojit is a Senior AI Engineer at EPAM Systems with 5.5 years "
            "of experience taking enterprise-scale AI systems from proof of "
            "concept to production. He is currently leading multiple AI "
            "initiatives."
        ),
        source_pages=(1,),
        aliases=(
            "years of experience",
            "how many years of experience",
            "how much experience do you have",
            "how much experience does he have",
            "how much experience does priyojit have",
            "what is priyojit's current role",
            "where does priyojit currently work",
        ),
    ),
    FAQItem(
        question="Which agentic AI frameworks, models, and cloud platforms "
        "does he use?",
        answer=(
            "His agentic AI experience includes multi-agent orchestration, "
            "tool calling, MCP server creation, A2A, Agentic RAG, and "
            "GraphRAG with LangChain, LangGraph, and AWS Strands Agents. He "
            "has used OpenAI, Gemini, Anthropic, Llama, and Mistral models "
            "on Azure OpenAI, AWS Bedrock, and Vertex AI."
        ),
        source_pages=(1,),
        aliases=(
            "what does priyojit specialize in",
            "what are his skills",
            "what are your skills",
            "specializations",
            "which agent frameworks does he use",
            "what llms and cloud platforms has he used",
        ),
    ),
    FAQItem(
        question="What RAG and GraphRAG technologies has he used?",
        answer=(
            "For RAG, Priyojit has used Azure AI Search, OpenSearch, and "
            "AlloyDB. For GraphRAG, he has used Neo4j."
        ),
        source_pages=(1,),
        aliases=(
            "what vector databases has he used",
            "which graph database has he used",
        ),
    ),
    FAQItem(
        question="How does he secure and deploy AI agents?",
        answer=(
            "He secures AI systems with pre- and post-guardrails and "
            "RBAC/ABAC. He deploys with Kubernetes, sandboxed agents and "
            "egress control, Docker, and serverless platforms across Azure, "
            "AWS, and GCP, using GitHub Actions CI/CD."
        ),
        source_pages=(1,),
        aliases=(
            "how does he secure ai systems",
            "how does he deploy ai agents",
            "what security controls does he use",
        ),
    ),
    FAQItem(
        question="What multimodal AI and computer vision experience does he "
        "have?",
        answer=(
            "He has experience in multimodal AI and computer vision, "
            "including YOLO, Detectron2, Grounding DINO, and CLIP."
        ),
        source_pages=(1,),
        aliases=(
            "what computer vision models has he used",
            "what cv experience does he have",
        ),
    ),
    FAQItem(
        question="What are some of Priyojit's recent projects?",
        answer=(
            "Recent work includes an agentic project-planning assistant for "
            "Primavera P6, an agentic SDLC accelerator, and an Agentic "
            "RFP/RFQ intelligence system. The resume also covers "
            "product-data extraction, an enterprise knowledge chatbot, and "
            "computer vision for furnace optimization."
        ),
        source_pages=(1, 2),
        aliases=(
            "show me your projects",
            "tell me about your recent projects",
            "project experience",
        ),
    ),
    FAQItem(
        question="Where has Priyojit worked, and what did he study?",
        answer=(
            "His experience includes EPAM Systems, Accenture, and Tata "
            "Consultancy Services, working as an AI Engineer and Senior AI "
            "Engineer. He earned an M.Tech in Embedded Systems from Vellore "
            "Institute of Technology and a B.Tech in Applied Electronics and "
            "Instrumentation from Techno International New Town."
        ),
        source_pages=(1, 2),
        aliases=(
            "where has priyojit worked",
            "work history",
            "previous companies",
            "where do you work",
            "what is priyojit's education",
            "education background",
            "where did you study",
        ),
    ),
    LEADERSHIP_FAQ,
    PROFILE_FAQ,
    NOTICE_PERIOD_FAQ,
    RESUME_DOWNLOAD_FAQ,
    DOMAINS_FAQ,
    FOUNDRY_FAQ,
    EVALUATION_METRICS_FAQ,
    # Added last, so the earlier [P#] note ids stay the same. Internals before
    # serving, so "LoRA bias" or "LoRA scaling" reach the internals note.
    MODEL_INTERNALS_FAQ,
    MODEL_SERVING_FAQ,
    CLOUD_SERVICES_FAQ,
    SYSTEM_DESIGN_FAQ,
    CUSTOMER_FAQ,
    SAFETY_DATA_FAQ,
    PENTEST_AGENT_FAQ,
    DATABRICKS_FAQ,
    GRAPH_FAQ,
    SPEC_DRIVEN_FAQ,
    DATA_ENGINEERING_FAQ,
    TEXT2QUERY_FAQ,
    CLICKHOUSE_FAQ,
)


def normalize_question(question: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", question.casefold()).strip()


# Words visitors commonly misspell that are not already in the stored answers.
_EXTRA_VOCABULARY = (
    "summarize summarise summary overview resume notice period joining "
    "forward deployed engineer leadership technical agile scrum sprint "
    "sprints planning management manage managed managing integration layers "
    "projects experience salary salaries compensation remuneration package "
    "stipend relocate relocation married marital religion expected current "
    "priyojit domain domains industry industries finance financial banking "
    "fintech construction infrastructure built environment petroleum "
    "procurement tenders bidding cybersecurity security penetration "
    "vulnerability assessment ethical hacking adversarial teaming foundry "
    "microsoft azure precision recall reciprocal faithfulness groundedness "
    "grounded relevancy relevance evaluation evaluate metrics retrieval "
    "serving inference finetuning quantization quantisation kubernetes "
    "cluster clusters kafka queue queues messaging vault transformer "
    "transformers attention quantize quantized freezing frozen rankers "
    "ranker encoder decoder scaling design scalable distributed customer "
    "customers client clients satisfaction engagement stakeholder "
    "stakeholders supervised reinforcement reward alignment interpreter "
    "interpreters sandbox sandboxed malicious duplicate duplicates "
    "deduplication reranker rerankers reranking message messages "
    "databricks unity catalog lakehouse lakebase durable graphdb graphrag "
    "neo4j cypher knowledge ontology ontologies text2sql text2cypher "
    "specification contracts clickhouse backpressure"
)
_MIN_CORRECTABLE_LENGTH = 4
_SPELLING_CUTOFF = 0.8
_PHRASE_SIMILARITY = 0.9


@lru_cache(maxsize=1)
def _vocabulary() -> frozenset[str]:
    text = " ".join(
        part
        for item in FAQS
        for part in (
            item.question,
            item.answer if item.answer_vocabulary else "",
            *item.aliases,
        )
    )
    words = normalize_question(f"{text} {_EXTRA_VOCABULARY}").split()
    return frozenset(
        word for word in words if len(word) >= _MIN_CORRECTABLE_LENGTH
    )


@lru_cache(maxsize=512)
def correct_spelling(question: str) -> str:
    """Normalize the question and fix likely typos against the FAQ vocabulary.

    "whats his notise period" -> "whats his notice period". Only words of four
    or more letters that are not already known are corrected, to their closest
    known word (similarity >= 0.8); anything without a close match is kept.
    """
    vocabulary = _vocabulary()
    corrected = []
    for word in normalize_question(question).split():
        if len(word) >= _MIN_CORRECTABLE_LENGTH and word not in vocabulary:
            matches = difflib.get_close_matches(
                word, vocabulary, n=1, cutoff=_SPELLING_CUTOFF
            )
            word = matches[0] if matches else word
        corrected.append(word)
    return " ".join(corrected)


def _match(normalized: str, faqs: tuple[FAQItem, ...]) -> FAQItem | None:
    for item in faqs:
        phrases = (item.question, *item.aliases)
        if normalized in {normalize_question(phrase) for phrase in phrases}:
            return item
    for item in faqs:
        if item.pattern and re.search(item.pattern, normalized):
            return item
    return None


def _closest_phrase(
    normalized: str, faqs: tuple[FAQItem, ...]
) -> FAQItem | None:
    best: tuple[float, FAQItem | None] = (0.0, None)
    for item in faqs:
        for phrase in (item.question, *item.aliases):
            ratio = difflib.SequenceMatcher(
                None, normalized, normalize_question(phrase)
            ).ratio()
            if ratio > best[0]:
                best = (ratio, item)
    return best[1] if best[0] >= _PHRASE_SIMILARITY else None


def find_faq(question: str, faqs: Iterable[FAQItem] = FAQS) -> FAQItem | None:
    """Match a question to a stored answer, tolerating common spelling
    mistakes.

    Tries, in order: an exact (normalized) question or alias, a topic pattern,
    the same two after spelling correction, and finally a near-identical
    suggested question or alias (for example a missing or swapped letter).
    """
    normalized = normalize_question(question)
    if not normalized:
        return None
    faqs = tuple(faqs)
    corrected = correct_spelling(question)
    return (
        _match(normalized, faqs)
        or (_match(corrected, faqs) if corrected != normalized else None)
        or _closest_phrase(corrected, faqs)
    )


PROFILE_NOTE_IDS: dict[str, FAQItem] = {
    f"P{index}": item
    for index, item in enumerate(
        (item for item in FAQS if not item.from_resume), start=1
    )
}

_CITATION_MARKERS = re.compile(r"\s*\[S\d+\]")
_NOTE_LINE = re.compile(r"\n\n\*[^*\n]+\*\s*$")


def faq_prompt_section() -> str:
    """The stored FAQ answers, as a system-prompt section the agent answers
    from.
    """
    lines = [
        "## Frequently asked questions (answer directly from these)",
        "",
        (
            "These are Priyojit's stored, approved answers. When a question "
            "matches one"
        ),
        (
            "(even if it is misspelled or phrased differently), answer "
            "directly from it."
        ),
        "",
        "### From the resume",
        "",
        (
            "Still call `search_resume` once and cite the resume passages "
            "with `[S#]`;"
        ),
        "use these answers to decide what to say.",
        "",
    ]
    for item in FAQS:
        if item.from_resume:
            answer = _CITATION_MARKERS.sub("", item.answer)
            lines += [f"**Q: {item.question}**", answer, ""]
    lines += [
        "### Shared by Priyojit (not in the resume)",
        "",
        (
            "Answer these from the text below and end every sentence or "
            "bullet that uses"
        ),
        (
            "one with its `[P#]` marker. Do not cite `[S#]` for them and do "
            "not add details"
        ),
        "that are not written here.",
        "",
    ]
    for note_id, item in PROFILE_NOTE_IDS.items():
        answer = _NOTE_LINE.sub("", item.answer)
        lines += [f"**[{note_id}] Q: {item.question}**", answer, ""]
    return "\n".join(lines).strip()
