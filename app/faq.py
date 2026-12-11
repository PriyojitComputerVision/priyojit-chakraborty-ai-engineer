import re
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict


class FAQItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    question: str
    answer: str
    aliases: tuple[str, ...] = ()
    source_pages: tuple[int, ...]


# Built only from facts in the other stored answers below (all taken from the
# resume). [S1] = page 1, [S2] = page 2, matching source_pages.
RESUME_SUMMARY_FAQ = FAQItem(
    question="Can you summarize Priyojit's resume?",
    answer=(
        "Priyojit Chakraborty is a **Senior AI Engineer at EPAM Systems** with **5.5 years "
        "of experience** taking enterprise-scale AI systems from proof of concept to "
        "production, and he currently leads multiple AI initiatives [S1].\n\n"
        "- **Agentic AI:** multi-agent orchestration, tool calling, MCP servers, A2A, "
        "Agentic RAG and GraphRAG with LangChain, LangGraph and AWS Strands Agents [S1].\n"
        "- **Models and cloud:** OpenAI, Gemini, Anthropic, Llama and Mistral models on "
        "Azure OpenAI, AWS Bedrock and Vertex AI [S1].\n"
        "- **Retrieval:** Azure AI Search, OpenSearch and AlloyDB for RAG, and Neo4j for "
        "GraphRAG [S1].\n"
        "- **Computer vision:** multimodal AI with YOLO, Detectron2, Grounding DINO and "
        "CLIP [S1].\n"
        "- **Production readiness:** pre- and post-guardrails, RBAC/ABAC, Kubernetes, "
        "Docker, serverless and GitHub Actions CI/CD across Azure, AWS and GCP [S1].\n"
        "- **Recent projects:** an agentic project-planning assistant for Primavera P6, "
        "an agentic SDLC accelerator and an Agentic RFP/RFQ intelligence system [S1][S2].\n"
        "- **Background:** EPAM Systems, Accenture and Tata Consultancy Services; M.Tech in "
        "Embedded Systems from Vellore Institute of Technology [S1][S2]."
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

FAQS: tuple[FAQItem, ...] = (
    RESUME_SUMMARY_FAQ,
    FAQItem(
        question="How much experience and what is Priyojit's current role?",
        answer=(
            "Priyojit is a Senior AI Engineer at EPAM Systems with 5.5 years of experience "
            "taking enterprise-scale AI systems from proof of concept to production. "
            "He is currently leading multiple AI initiatives."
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
        question="Which agentic AI frameworks, models, and cloud platforms does he use?",
        answer=(
            "His agentic AI experience includes multi-agent orchestration, tool calling, "
            "MCP server creation, A2A, Agentic RAG, and GraphRAG with LangChain, LangGraph, "
            "and AWS Strands Agents. He has used OpenAI, Gemini, Anthropic, Llama, and "
            "Mistral models on Azure OpenAI, AWS Bedrock, and Vertex AI."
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
            "For RAG, Priyojit has used Azure AI Search, OpenSearch, and AlloyDB. "
            "For GraphRAG, he has used Neo4j."
        ),
        source_pages=(1,),
        aliases=("what vector databases has he used", "which graph database has he used"),
    ),
    FAQItem(
        question="How does he secure and deploy AI agents?",
        answer=(
            "He secures AI systems with pre- and post-guardrails and RBAC/ABAC. "
            "He deploys with Kubernetes, sandboxed agents and egress control, Docker, "
            "and serverless platforms across Azure, AWS, and GCP, using GitHub Actions CI/CD."
        ),
        source_pages=(1,),
        aliases=(
            "how does he secure ai systems",
            "how does he deploy ai agents",
            "what security controls does he use",
        ),
    ),
    FAQItem(
        question="What multimodal AI and computer vision experience does he have?",
        answer=(
            "He has experience in multimodal AI and computer vision, including YOLO, "
            "Detectron2, Grounding DINO, and CLIP."
        ),
        source_pages=(1,),
        aliases=("what computer vision models has he used", "what cv experience does he have"),
    ),
    FAQItem(
        question="What are some of Priyojit's recent projects?",
        answer=(
            "Recent work includes an agentic project-planning assistant for Primavera P6, "
            "an agentic SDLC accelerator, and an Agentic RFP/RFQ intelligence system. "
            "The resume also covers product-data extraction, an enterprise knowledge "
            "chatbot, and computer vision for furnace optimization."
        ),
        source_pages=(1, 2),
        aliases=("show me your projects", "tell me about your recent projects", "project experience"),
    ),
    FAQItem(
        question="Where has Priyojit worked, and what did he study?",
        answer=(
            "His experience includes EPAM Systems, Accenture, and Tata Consultancy "
            "Services, working as an AI Engineer and Senior AI Engineer. He earned an "
            "M.Tech in Embedded Systems from Vellore Institute of Technology and a "
            "B.Tech in Applied Electronics and Instrumentation from Techno International "
            "New Town."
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
)


def normalize_question(question: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", question.casefold()).strip()


def find_faq(question: str, faqs: Iterable[FAQItem] = FAQS) -> FAQItem | None:
    normalized = normalize_question(question)
    if not normalized:
        return None
    for item in faqs:
        phrases = (item.question, *item.aliases)
        if normalized in {normalize_question(phrase) for phrase in phrases}:
            return item
    return None
