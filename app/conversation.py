import re
from collections.abc import Sequence
from typing import Any

from app.faq import correct_spelling, normalize_question
from app.guardrails import redact_sensitive_text

_GREETING_PREFIX = re.compile(
    r"^\s*(?:hi|hello|hey)(?:\s+there)?\b[\s,!?;:.-]*|"
    r"^\s*good\s+(?:morning|afternoon|evening)\b[\s,!?;:.-]*",
    re.IGNORECASE,
)

_SOCIAL_RESPONSES = {
    "hi": "Hi! What would you like to know about Priyojit's experience, projects, or skills?",
    "hello": "Hello! What would you like to know about Priyojit's experience, projects, or skills?",
    "hey": "Hey! What would you like to know about Priyojit's experience, projects, or skills?",
    "hey there": "Hey! What would you like to know about Priyojit's experience, projects, or skills?",
    "hi there": "Hi! What would you like to know about Priyojit's experience, projects, or skills?",
    "hello there": "Hello! What would you like to know about Priyojit's experience, projects, or skills?",
    "good morning": "Good morning! What would you like to know about Priyojit's experience, projects, or skills?",
    "good afternoon": "Good afternoon! What would you like to know about Priyojit's experience, projects, or skills?",
    "good evening": "Good evening! What would you like to know about Priyojit's experience, projects, or skills?",
    "how are you": "I'm doing well, thanks for asking! What would you like to know about Priyojit's work?",
    "how are you doing": "I'm doing well, thanks for asking! What would you like to know about Priyojit's work?",
    "how s it going": "Going well, thanks! What would you like to know about Priyojit's work?",
    "what s up": "Hi! I'm here to help you explore Priyojit's experience, projects, and skills.",
    "thanks": "You're welcome! What else would you like to know about Priyojit's experience or work?",
    "thank you": "You're welcome! What else would you like to know about Priyojit's experience or work?",
    "thanks a lot": "You're welcome! What else would you like to know about Priyojit's experience or work?",
    "thank you so much": "You're welcome! What else would you like to know about Priyojit's experience or work?",
    "bye": "Thanks for stopping by. Feel free to ask any time about Priyojit's experience, projects, or skills.",
    "goodbye": "Thanks for stopping by. Feel free to ask any time about Priyojit's experience, projects, or skills.",
    "see you": "See you! Feel free to come back with questions about Priyojit's experience or projects.",
    "what can you do": "I can help you explore Priyojit's resume, including his experience, projects, education, and technical skills.",
}
_SUMMARY_REQUEST = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would) you\s+)?"
    r"(?:also\s+)?(?:summari[sz]e|recap)(?:\s+(?:our|this|the))?\s+"
    r"(?:conversation|chat)(?:\s+so far)?(?:\s+(?:please|too|for me))?$"
)
_SUMMARY_ALIASES = {
    "give me a summary of our chat",
    "give me a summary of our conversation",
    "give me a summary of the conversation",
    "summary of this chat",
    "summary of our chat",
    "summary of our conversation",
    "summary of the conversation",
    "summarize what we discussed",
    "summarise what we discussed",
    "what have we discussed",
    "what have we discussed so far",
    "what did we discuss",
}
_PROFILE_OVERVIEW_REQUEST = re.compile(
    r"^(?:(?:please\s+)?(?:(?:can|could|would) you\s+)?"
    r"(?:tell me about|what can you tell me about|describe|who is)\s+"
    r"(?:priyojit(?: chakraborty)?|him|this person)|"
    r"(?:please\s+)?(?:(?:can|could|would) you\s+)?"
    r"give me (?:a|an) (?:professional )?"
    r"(?:overview|summary|profile) of "
    r"(?:priyojit(?: chakraborty)?|him|this person))$"
)
# "Summarize the resume", "give me a summary of his CV", "resume summary", "tl;dr"...
# These ask for a profile overview of the resume, not a recap of the chat.
_RESUME_SUMMARY_REQUEST = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:please\s+)?"
    r"(?:"
    r"(?:summari[sz]e|recap|sum up|outline|overview|describe|explain)"
    r"(?:\s+(?:priyojit(?: chakraborty)?(?: s)?|his|the|this))?\s+"
    r"(?:resume|cv|profile|background|career|experience)"
    r"|(?:give me|show me|write|share|provide)\s+(?:a|an)\s+"
    r"(?:(?:quick|short|brief|concise|professional|high level)\s+)?"
    r"(?:summary|overview|tl ?dr)\s+of\s+"
    r"(?:(?:priyojit(?: chakraborty)?(?: s)?|his|the|this)\s+)?"
    r"(?:resume|cv|profile|background|career|experience)"
    r"|(?:(?:a|the)\s+)?(?:resume|cv|profile)\s+(?:summary|overview)"
    r"|(?:a\s+)?(?:summary|overview)\s+of\s+(?:(?:priyojit(?: chakraborty)?(?: s)?|his|the|this)\s+)?"
    r"(?:resume|cv|profile)"
    r"|tl ?dr"
    r")(?:\s+(?:please|for me|in short|briefly))?$"
)
# Sent to the agent instead of a bare "summarize the resume", so the model
# writes a cited profile overview rather than treating it as a chat recap.
OVERVIEW_AGENT_QUESTION = (
    "Give a concise professional overview of Priyojit based on his resume: his "
    "current role and employer, years of experience, core technical skills, the "
    "domains he has worked in, and notable projects. Search the resume once and "
    "cite every claim with its [S#] marker."
)
_TOOL_SOURCE = re.compile(r"\[(S\d+)\]\s+\[Resume page (\d+)\]")
_SOURCE_CITATION = re.compile(r"\[(S\d+)\]")


PERSONAL_TOPIC_ANSWER = (
    "Priyojit is the right person to answer this, not me. For salary, compensation "
    "and other personal details, please connect with him directly using the contact "
    "form on this page or on "
    "[LinkedIn](https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/)."
)

# Questions only Priyojit himself should answer: compensation, job-search intent
# and personal life. Answered without any model call. Notice period and joining
# availability are answered from a stored FAQ (app.faq.NOTICE_PERIOD_FAQ).
_PERSONAL_TOPIC = re.compile(
    r"\b("
    r"salary|salaries|ctc|compensation|remuneration|pay ?scale|pay package|"
    r"(current|expected|desired) (pay|package|ctc|salary)|salary hike|"
    r"stipend|how much (does|do|did) (he|you|priyojit) (earn|make|get paid)|"
    r"(looking|searching|open) (for|to) (a )?(new )?(switch|change|job|jobs|"
    r"opportunit(y|ies)|roles?|offers?)|job (switch|change|hunt(ing)?|search)|"
    r"(switch|change|leave|quit)(ing)? (his |your )?(job|company|employer|epam)|"
    r"relocat(e|ion)|"
    r"counter ?offer|(his|your) age|how old|date of birth|married|marital|"
    r"girlfriend|wife|religion|caste|home address|where does he live|"
    r"political|health condition"
    r")\b",
    re.IGNORECASE,
)


def personal_topic_response(question: str) -> str | None:
    """Return the deferral answer for topics Priyojit should answer himself."""
    if _PERSONAL_TOPIC.search(question) or _PERSONAL_TOPIC.search(correct_spelling(question)):
        return PERSONAL_TOPIC_ANSWER
    return None


def prepare_conversational_message(question: str) -> tuple[str, str | None]:
    cleaned_question = _GREETING_PREFIX.sub("", question, count=1).strip()
    lookup_text = cleaned_question or question
    response = _SOCIAL_RESPONSES.get(normalize_question(lookup_text))
    return cleaned_question or question, response


def is_conversation_summary_request(question: str) -> bool:
    normalized = normalize_question(question)
    return normalized in _SUMMARY_ALIASES or bool(_SUMMARY_REQUEST.fullmatch(normalized))


def is_resume_summary_request(question: str) -> bool:
    return bool(_RESUME_SUMMARY_REQUEST.fullmatch(normalize_question(question)))


def is_resume_overview_request(question: str) -> bool:
    normalized = normalize_question(question)
    return bool(_PROFILE_OVERVIEW_REQUEST.fullmatch(normalized)) or is_resume_summary_request(
        question
    )


def agent_question(question: str) -> str:
    """The text sent to the agent: resume-summary requests become an explicit,
    citation-required overview question; everything else is passed unchanged."""
    return OVERVIEW_AGENT_QUESTION if is_resume_summary_request(question) else question


def _message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def _shorten_summary_answer(answer: str) -> str:
    if len(answer) <= 320:
        return answer
    citations = list(dict.fromkeys(_SOURCE_CITATION.findall(answer)))
    without_citations = _SOURCE_CITATION.sub("", answer).strip()
    excerpt = without_citations[:270].rsplit(" ", 1)[0].rstrip(" ,;:")
    suffix = " ".join(citations)
    return f"{excerpt}… {suffix}".strip()


def summarize_conversation(
    messages: Sequence[Any],
) -> tuple[str, list[dict[str, int | str]]]:
    turns: list[tuple[str, str, dict[str, int]]] = []
    current_question: str | None = None
    current_sources: dict[str, int] = {}

    for message in messages:
        message_type = getattr(message, "type", None)
        text = _message_text(getattr(message, "content", None)).strip()
        if message_type == "human":
            current_question = redact_sensitive_text(text)
            current_sources = {}
        elif message_type == "tool" and current_question:
            current_sources.update(
                (source_id, int(page))
                for source_id, page in _TOOL_SOURCE.findall(text)
            )
        elif (
            message_type == "ai"
            and current_question
            and text
            and not getattr(message, "tool_calls", None)
        ):
            turns.append(
                (current_question, redact_sensitive_text(text), current_sources.copy())
            )
            current_question = None
            current_sources = {}

    if not turns:
        no_history = (
            "We haven't discussed any resume questions yet. Ask me about Priyojit's "
            "experience, projects, or technical skills."
        )
        return no_history, []

    summary_lines = ["Here's a quick recap of our conversation:"]
    summary_sources: list[dict[str, int | str]] = []
    next_source_number = 1
    for question, original_answer, turn_sources in turns[-3:]:
        answer = " ".join(original_answer.split())
        replacements: dict[str, str] = {}
        for source_id in dict.fromkeys(_SOURCE_CITATION.findall(answer)):
            page = turn_sources.get(source_id)
            if page is None:
                continue
            replacement = f"S{next_source_number}"
            next_source_number += 1
            replacements[source_id] = replacement
            summary_sources.append(
                {
                    "id": replacement,
                    "page": page,
                    "url": f"/api/resume/page/{page}",
                }
            )
        for source_id, replacement in replacements.items():
            answer = answer.replace(f"[{source_id}]", f"[{replacement}]")
        summary_lines.append(f"- You asked: {question}")
        summary_lines.append(f"  We covered: {_shorten_summary_answer(answer)}")

    return "\n".join(summary_lines), summary_sources
