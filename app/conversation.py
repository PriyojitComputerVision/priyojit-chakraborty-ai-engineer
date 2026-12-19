import difflib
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
    "hi": "Hi! What would you like to know about Priyojit's experience, "
    "projects, or skills?",
    "hello": "Hello! What would you like to know about Priyojit's "
    "experience, projects, or skills?",
    "hey": "Hey! What would you like to know about Priyojit's experience, "
    "projects, or skills?",
    "hey there": "Hey! What would you like to know about Priyojit's "
    "experience, projects, or skills?",
    "hi there": "Hi! What would you like to know about Priyojit's "
    "experience, projects, or skills?",
    "hello there": "Hello! What would you like to know about Priyojit's "
    "experience, projects, or skills?",
    "good morning": "Good morning! What would you like to know about "
    "Priyojit's experience, projects, or skills?",
    "good afternoon": "Good afternoon! What would you like to know about "
    "Priyojit's experience, projects, or skills?",
    "good evening": "Good evening! What would you like to know about "
    "Priyojit's experience, projects, or skills?",
    "how are you": "I'm doing well, thanks for asking! What would you like "
    "to know about Priyojit's work?",
    "how are you doing": "I'm doing well, thanks for asking! What would you "
    "like to know about Priyojit's work?",
    "how s it going": "Going well, thanks! What would you like to know "
    "about Priyojit's work?",
    "what s up": "Hi! I'm here to help you explore Priyojit's experience, "
    "projects, and skills.",
    "thanks": "You're welcome! What else would you like to know about "
    "Priyojit's experience or work?",
    "thank you": "You're welcome! What else would you like to know about "
    "Priyojit's experience or work?",
    "thanks a lot": "You're welcome! What else would you like to know about "
    "Priyojit's experience or work?",
    "thank you so much": "You're welcome! What else would you like to know "
    "about Priyojit's experience or work?",
    "bye": "Thanks for stopping by. Feel free to ask any time about "
    "Priyojit's experience, projects, or skills.",
    "goodbye": "Thanks for stopping by. Feel free to ask any time about "
    "Priyojit's experience, projects, or skills.",
    "see you": "See you! Feel free to come back with questions about "
    "Priyojit's experience or projects.",
    "what can you do": "I can help you explore Priyojit's resume, including "
    "his experience, projects, education, and technical "
    "skills.",
}
IDENTITY_ANSWER = (
    "I am Priyojit's assistant. I can answer questions about his experience, "
    "projects, and skills from his resume. What would you like to know?"
)
# "Who are you?", "what's your name", "are you a bot / human / Priyojit?",
# "introduce yourself"... (matched on the normalized question).
_IDENTITY_REQUEST = re.compile(
    r"^(?:(?:and|so|ok|okay|wait|hmm|sorry)\s+)?(?:who\s+(?:are|r)\s+(?:you|"
    r"u)(?:\s+(?:exactly|really|again))?|who\s+is\s+this|who\s+am\s+i\s+"
    r"(?:talking|chatting|speaking)\s+(?:to|with)|what\s+(?:are|r)\s+(?:you|"
    r"u)|what\s+(?:is|s)\s+your\s+name|(?:do\s+you\s+have|"
    r"tell\s+me)\s+your\s+name|your\s+name|"
    r"(?:please\s+)?introduce\s+yourself|tell\s+me\s+about\s+yourself|are\s+"
    r"(?:you|u)\s+(?:a\s+|an\s+)?(?:bot|robot|ai|human|real|person|chatbot|"
    r"assistant|priyojit)(?:\s+or\s+(?:a\s+|an\s+)?(?:bot|robot|ai|human|"
    r"real person|person))?|is\s+this\s+(?:a\s+)?(?:bot|ai|priyojit|a real "
    r"person))(?:\s+(?:please|then|now))?$"
)


def identity_response(question: str) -> str | None:
    """'Who are you?' and similar: the assistant introduces itself."""
    if _IDENTITY_REQUEST.fullmatch(normalize_question(question)):
        return IDENTITY_ANSWER
    return None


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
# "Summarize the resume", "give me a summary of his CV", "resume summary",
# "tl;dr"... These ask for a profile overview of the resume, not a recap of the
# chat.
_RESUME_SUMMARY_REQUEST = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:"
    r"(?:summari[sz]e|recap|sum up|outline|overview|describe|explain)(?:\s+"
    r"(?:priyojit(?: chakraborty)?(?: s)?|his|the|this))?\s+(?:resume|cv|"
    r"profile|background|career|experience)|(?:give me|show "
    r"me|write|share|provide)\s+(?:a|an)\s+(?:(?:quick|short|brief|concise|"
    r"professional|high level)\s+)?(?:summary|overview|tl "
    r"?dr)\s+of\s+(?:(?:priyojit(?: chakraborty)?(?: "
    r"s)?|his|the|this)\s+)?(?:resume|cv|profile|background|career|"
    r"experience)|(?:(?:a|the)\s+)?(?:resume|cv|profile)\s+(?:summary|"
    r"overview)|(?:a\s+)?(?:summary|overview)\s+of\s+(?:(?:priyojit(?: "
    r"chakraborty)?(?: s)?|his|the|this)\s+)?(?:resume|cv|profile)|tl "
    r"?dr)(?:\s+(?:please|for me|in short|briefly))?$"
)
# Sent to the agent instead of a bare "summarize the resume", so the model
# writes a cited profile overview rather than treating it as a chat recap.
OVERVIEW_AGENT_QUESTION = (
    "Give a concise professional overview of Priyojit based on his resume: "
    "his current role and employer, years of experience, core technical "
    "skills, the domains he has worked in, and notable projects. Search the "
    "resume once and cite every claim with its [S#] marker."
)
_TOOL_SOURCE = re.compile(r"\[(S\d+)\]\s+\[Resume page (\d+)\]")
_SOURCE_CITATION = re.compile(r"\[(S\d+)\]")


PERSONAL_TOPIC_ANSWER = (
    "Priyojit is the right person to answer this, not me. For salary, "
    "compensation and other personal details, please connect with him "
    "directly using the contact form on this page or on "
    "[LinkedIn]"
    "(https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/)."
)

# Questions only Priyojit himself should answer: compensation, job-search
# intent and personal life. Answered without any model call. Notice period and
# joining availability are answered from a stored FAQ
# (app.faq.NOTICE_PERIOD_FAQ).
_PERSONAL_TOPIC = re.compile(
    r"\b(salary|salaries|ctc|compensation|remuneration|pay ?scale|pay "
    r"package|(current|expected|desired) (pay|package|ctc|salary)|salary "
    r"hike|stipend|how much (does|do|did) (he|you|priyojit) (earn|make|get "
    r"paid)|(looking|searching|open) (for|to) (a )?(new "
    r")?(switch|change|job|jobs|opportunit(y|ies)|roles?|offers?)|job "
    r"(switch|change|hunt(ing)?|search)|(switch|change|leave|quit)(ing)? "
    r"(his |your )?(job|company|employer|epam)|relocat(e|ion)|counter "
    r"?offer|(his|your) age|how old|date of birth|married|marital|girlfriend|"
    r"wife|religion|caste|home address|where does he live|political|health "
    r"condition)\b",
    re.IGNORECASE,
)


def personal_topic_response(question: str) -> str | None:
    """Return the deferral answer for topics Priyojit should answer himself."""
    if _PERSONAL_TOPIC.search(question) or _PERSONAL_TOPIC.search(
        correct_spelling(question)
    ):
        return PERSONAL_TOPIC_ANSWER
    return None


# Questions about the assistant or the site rather than the resume: how it
# reads the resume, what powers it, its code or prompt, and signing in,
# passwords or the admin lock. Refused before the model with the plain
# out-of-scope reply, so the agent never searches for them and nothing about
# the tools, the prompt or the admin panel reaches the visitor. "What tools do
# you use?" alone stays a resume question (phrased to Priyojit).
_ASSISTANT = (
    r"(?:you|u|this\s+(?:bot|assistant|chat\s?bot|chat|site|website|app|"
    r"tool|page))"
)
_ASSISTANT_INTERNALS = re.compile(
    r"\breverse[\s-]?engineer"
    rf"|\bhow\s+(?:are|r|do|did|does|can|could)\s+{_ASSISTANT}\s+(?:even\s+)?"
    r"(?:read|access|fetch|search|scan|pars|retriev|get|look|go)\w*\b.{0,40}"
    r"\b(?:resume|cv|pdf|document|file|data|info\w*|answers?)\b"
    rf"|\bhow\s+(?:are|r)\s+{_ASSISTANT}\s+doing\s+(?:this|that|it)\b"
    rf"|\bhow\s+(?:do|does|did)\s+{_ASSISTANT}\s+(?:work|function)"
    r"(?:\s+(?:internally|behind\s+the\s+scenes|under\s+the\s+hood))?"
    r"\s*[?.!]*\s*$"
    rf"|\bhow\s+(?:were|was)\s+{_ASSISTANT}\s+(?:built|made|created|"
    r"developed|coded|programmed|trained|designed)\b"
    r"|\b(?:what|which)\s+(?:tools?|tech\w*|methods?|models?|llms?|apis?|"
    r"stack|frameworks?|libraries|database|db)\b.{0,30}\b(?:you|u)\b.{0,15}"
    r"\bus\w*\b.{0,15}\b(?:to|for)\s+(?:read|access|search|answer|fetch|"
    r"retriev|pars|scan)\w*"
    r"|\b(?:what|which)\s+(?:tools?|tech\w*|models?|llms?|ai|apis?|stack|"
    r"frameworks?|database|db)\b.{0,25}\b(?:power\w*|behind|runs?|running)"
    rf"\b.{{0,15}}\b{_ASSISTANT}\b"
    r"|\b(?:your|this\s+(?:bot|assistant|chat\s?bot|site|website|app)(?:'?s)?)"
    r"\s+(?:source\s+code|code\s?base|architecture|back\s?end|system\s+"
    r"prompt|prompts?|instructions|config(?:uration)?|api\s+keys?|internals|"
    r"implementation|tool\s?calls?|tools|vector\s+(?:db|database|store)|"
    r"database|embeddings?|llm|language\s+model|ai\s+model|model)\b",
    re.IGNORECASE,
)
_SITE_ACCESS = re.compile(
    r"\b(?:log\s?in|login|logging\s+in|sign\s?in|signing\s+in|log\s?on|"
    r"passwords?|passcodes?|passkeys?|credentials?|otp|2fa|admin\s+(?:panel|"
    r"page|access|account|login|dashboard|rights|area)|the\s+lock|lock\s+"
    r"icon|padlock|unlock\w*|reset\s+(?:it|my|the|your))\b",
    re.IGNORECASE,
)
_ABOUT_PRIYOJIT = re.compile(
    r"\b(?:he|his|him|priyojit|chakraborty|resume|cv)\b", re.IGNORECASE
)


def is_assistant_or_site_question(question: str) -> bool:
    """About the assistant's workings or signing in to the site, not the
    resume ("how are you reading his resume?", "how do I log in to the
    lock?"). Sign-in words count only when the message isn't about Priyojit
    ("did he build a login system?" is a resume question)."""
    if _ASSISTANT_INTERNALS.search(question):
        return True
    return bool(
        _SITE_ACCESS.search(question) and not _ABOUT_PRIYOJIT.search(question)
    )


# Small talk mixed in one message ("hi, who are you and how are you?") gets
# one reply covering every part, in a fixed, natural order.
_PART_SPLIT = re.compile(
    r"\s*(?:[?.!,;:]+|\band\b|&|\balso\b)\s*", re.IGNORECASE
)
_GREETING_PARTS = {
    "hi",
    "hello",
    "hey",
    "hi there",
    "hello there",
    "hey there",
    "good morning",
    "good afternoon",
    "good evening",
}
_WELLBEING_PARTS = {
    "how are you",
    "how are you doing",
    "how s it going",
    "what s up",
    "how do you do",
    "how are things",
    "how is it going",
    "how r u",
    "how are u",
}
_THANKS_PARTS = {"thanks", "thank you", "thanks a lot", "thank you so much"}
_CAPABILITY_PARTS = {"what can you do", "how can you help", "what do you do"}
_FAREWELL_PARTS = {
    "bye",
    "goodbye",
    "see you",
    "see ya",
    "take care",
    "good night",
}
_SMALL_TALK_CLOSING = (
    "I can answer questions about his experience, projects, and skills from "
    "his resume. What would you like to know?"
)


def _small_talk_kind(part: str) -> str | None:
    normalized = normalize_question(part)
    if not normalized:
        return "empty"
    if normalized in _GREETING_PARTS:
        return "greeting"
    if identity_response(normalized):
        return "identity"
    if normalized in _WELLBEING_PARTS:
        return "wellbeing"
    if normalized in _THANKS_PARTS:
        return "thanks"
    if normalized in _CAPABILITY_PARTS:
        return "capability"
    if normalized in _FAREWELL_PARTS:
        return "farewell"
    return None


def _part_kinds(part: str) -> list[str | None]:
    """Kinds in one part; a leading greeting ("hi who are you") counts
    separately.
    """
    greeting = _GREETING_PREFIX.match(part)
    rest = part[greeting.end() :] if greeting else part
    kinds: list[str | None] = (
        ["greeting"] if greeting and greeting.group().strip() else []
    )
    if rest.strip():
        kinds.append(_small_talk_kind(rest))
    return kinds or [_small_talk_kind(part)]


# The reply to each kind of small talk, in the order they are combined.
_SMALL_TALK_REPLIES = (
    ("greeting", "Hi!"),
    ("identity", "I am Priyojit's assistant."),
    ("wellbeing", "I'm doing well, thanks for asking!"),
    ("thanks", "You're welcome!"),
)


def _small_talk_pieces(kinds: list[str | None]) -> list[str]:
    """The replies to the kinds of small talk found, in a fixed order."""
    return [reply for kind, reply in _SMALL_TALK_REPLIES if kind in kinds]


def combined_small_talk_response(question: str) -> str | None:
    """A reply when a message is only several small-talk parts, else None."""
    kinds = [
        kind
        for part in _PART_SPLIT.split(question)
        for kind in _part_kinds(part)
    ]
    kinds = [kind for kind in kinds if kind != "empty"]
    if len(kinds) < 2 or None in kinds:
        return None
    pieces = _small_talk_pieces(kinds)
    if "farewell" in kinds:
        pieces.append(
            "Thanks for stopping by. Feel free to come back with questions "
            "about Priyojit's experience, projects, or skills."
        )
    else:
        pieces.append(_SMALL_TALK_CLOSING)
    return " ".join(pieces)


# ---- Question decomposition
# ------------------------------------------------------- "Hi! What are your
# core skills? What's your experience?" holds two questions; "tell me about
# Priyojit and what projects use those skills" holds two related ones. Messages
# are split only at question boundaries (?, ;, or "and"/"," before a new
# question word), so "Azure and AWS" stays one question.
_QUESTION_START = (
    r"(?:what|which|where|when|who|whom|why|how|does|do|did|is|are|was|were|"
    r"has|have|had|can|could|will|would|tell|list|describe|give|show|explain|"
    r"share|summari[sz]e|name|mention)"
)
_QUESTION_SPLIT = re.compile(
    rf"\s*(?:[?;!]+|\.\s+(?={_QUESTION_START}\b)|,\s*(?:and\s+|also\s+)?(?="
    rf"{_QUESTION_START}\b)"
    rf"|\s+(?:and|also|plus)\s+(?={_QUESTION_START}\b))\s*",
    re.IGNORECASE,
)
_IMPERATIVE_START = re.compile(
    r"^(?:tell|list|describe|give|show|explain|share|summari[sz]e|name|"
    r"mention)\b",
    re.IGNORECASE,
)
MAX_SUB_QUESTIONS = 4


def _question_parts(question: str) -> list[str]:
    return [
        part.strip(" ,.")
        for part in _QUESTION_SPLIT.split(question)
        if part.strip(" ,.")
    ]


def polish_question(part: str) -> str:
    """Tidy one sub-question so it stands alone: questions put to the assistant
    ("your skills") are about Priyojit, it starts with a capital letter and
    ends with "?" (or "." for requests such as "Tell me about ...")."""
    text = " ".join(part.split()).strip(" ,.?!")
    # Fix misspellings ("expereince"), keeping the original casing when none.
    corrected = correct_spelling(text)
    if corrected != normalize_question(text):
        text = corrected
    text = re.sub(
        r"\b(what|where|who|how|that)[’']s\b",
        r"\1 is",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(what|where|who|how|that) s\b", r"\1 is", text, flags=re.IGNORECASE
    )
    # "those skills", "these projects" in a later part point back to
    # Priyojit's.
    text = re.sub(
        r"\b(?:those|these|the same)\s+(?=\w)",
        "Priyojit's ",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\byourself\b", "Priyojit", text, flags=re.IGNORECASE)
    text = re.sub(r"\byour\b", "Priyojit's", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:you|u)\b", "Priyojit", text, flags=re.IGNORECASE)
    text = re.sub(r"\bpriyojit\b", "Priyojit", text, flags=re.IGNORECASE)
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return f"{text}." if _IMPERATIVE_START.match(text) else f"{text}?"


def decompose_question(question: str) -> list[str]:
    """The separate, polished questions in a message (one if it has one)."""
    parts = [
        polish_question(part)
        for part in _question_parts(question)
        if re.search(r"[^\W\d_]", part) and _small_talk_kind(part) is None
    ]
    unique = list(dict.fromkeys(part for part in parts if len(part) > 3))
    return unique[:MAX_SUB_QUESTIONS] or [question]


def _classify_part(part: str) -> tuple[list[str | None], str]:
    """The small-talk kinds in one question part, and the part left to
    answer from the resume ("" when the part is only small talk)."""
    kinds: list[str | None] = []
    greeting = _GREETING_PREFIX.match(part)
    rest = part[greeting.end() :].strip() if greeting else part
    if greeting and greeting.group().strip():
        kinds.append("greeting")
    if not rest:
        return kinds, ""
    kind = _small_talk_kind(rest)
    if kind and kind != "empty":
        return [*kinds, kind], ""
    return kinds, rest


def split_small_talk(question: str) -> tuple[str, str]:
    """For a message mixing small talk with resume questions, return the
    small-talk reply to put before the answer and the resume part to answer.
    Otherwise ("", question)."""
    kinds: list[str | None] = []
    resume_parts: list[str] = []
    for part in _question_parts(question):
        part_kinds, rest = _classify_part(part)
        kinds.extend(part_kinds)
        if rest:
            resume_parts.append(rest)
    if not kinds or not resume_parts:
        return "", question
    pieces = _small_talk_pieces(kinds)
    rest_text = " ".join(
        part if part.endswith(("?", ".")) else f"{part}?"
        for part in resume_parts
    )
    return " ".join(pieces), rest_text


# Feedback about the assistant itself ("but you were answering", "why can't you
# answer?", "that's wrong"): an apology and a nudge, not a resume search.
FEEDBACK_ANSWER = (
    "Sorry about that. I only answer when I can back every point with "
    "Priyojit's "
    "resume, and I couldn't for that one. Try a specific question, for "
    "example "
    '"What did he build at EPAM?", "Which cloud platforms has he used?" or '
    '"What are his core skills?" If an answer missed, press the thumbs down '
    "(👎) "
    "under it and tell Felix or Fern, the feedback agents, what went wrong: "
    "it goes "
    "straight to Priyojit."
)
_FEEDBACK = re.compile(
    r"^(?:but\s+|so\s+|hey\s+|why\s+)?(?:(?:you|u)\s+(?:were|was|are|just)\s+"
    r"(?:answering|replying|working|fine)(?:\s+(?:before|earlier|just "
    r"now))?|why\s+(?:can t|cant|cannot|won t|didn t|did not|don "
    r"t)\s+(?:you|u)\s+(?:answer|reply|respond)(?:\s+(?:this|that|it|me))?|"
    r"(?:you|u)\s+(?:can t|cant|cannot|didn t|did not|don "
    r"t)\s+(?:answer|reply|respond)(?:\s+(?:this|that|it|anything))?|(?:that "
    r"s|thats|that is|this is|you re|youre|you are|that was|this "
    r"was)\s+(?:wrong|incorrect|not right|not true|useless|bad|broken|not "
    r"helpful|unhelpful)|(?:that|this|your|the)\s+(?:answer|reply|"
    r"response)\s+(?:is|was)\s+(?:wrong|incorrect|not right|not "
    r"true|useless|bad|not helpful|unhelpful)|(?:bad|wrong|useless|unhelpful|"
    r"incorrect)\s+(?:answer|reply|response)|(?:answer|reply)\s+(?:me|"
    r"properly|the question)|try again|(?:it|you)\s+(?:is\s+|"
    r"are\s+)?not\s+working|(?:what|why)\s+happened)(?:\s+(?:please|now|then|"
    r"again))?$"
)


def feedback_response(question: str) -> str | None:
    return (
        FEEDBACK_ANSWER
        if _FEEDBACK.fullmatch(normalize_question(question))
        else None
    )


# Opinion and ranking questions ("is he the best?", "should I hire him?"): the
# assistant doesn't rank people, but answers with the evidence the resume
# holds.
OPINION_PREFIX = (
    "I can't rank people or give a personal opinion, but here is what his "
    "resume shows:"
)
OPINION_AGENT_QUESTION = (
    "What are Priyojit's strongest achievements, skills and measurable impact "
    "according to his resume?"
)
_OPINION = re.compile(
    r"^(?:so\s+|ok\s+|okay\s+|honestly\s+|tell "
    r"me\s+)?(?:(?:is|was)\s+(?:he|priyojit|this guy|this "
    r"person)\s+(?:really\s+|actually\s+)?(?:the\s+|a\s+)?(?:best|good|great|"
    r"better|worth\s+(?:it|hiring)|talented|smart|skilled|competent|reliable|"
    r"any good|good enough|top|strong|the right (?:person|fit|choice)|a good "
    r"(?:fit|hire|choice|engineer|candidate))|how\s+good\s+is\s+(?:he|"
    r"priyojit)|(?:should|would|must)\s+(?:i|we|you)\s+hire\s+(?:him|"
    r"priyojit)|why\s+should\s+(?:i|we)\s+(?:hire|choose|pick)\s+(?:him|"
    r"priyojit)|(?:rate|rank)\s+(?:him|priyojit)|is\s+(?:he|"
    r"priyojit)\s+better\s+than\s+.+)(?:\s+(?:engineer|candidate|developer|"
    r"choice|one|at (?:this|it|ai)|in (?:ai|this field)))?(?:\s+(?:or "
    r"not|really|honestly|please))?$"
)


def reframe_opinion(question: str) -> tuple[str, str] | None:
    """(prefix, evidence question) for an opinion question, else None."""
    if _OPINION.fullmatch(normalize_question(question)):
        return OPINION_PREFIX, OPINION_AGENT_QUESTION
    return None


# English only for now. Checked before the agent (no model call), and the page
# runs the same check before sending. A message is not English when it is
# mostly in another script (Hindi, Bengali, Arabic, Chinese...), or has two or
# more words that only other languages use (Spanish, French, German,
# Portuguese, Italian, Hinglish) outnumbering common English words more than
# two to one.
ENGLISH_ONLY_ANSWER = (
    "I can respond in English only. Please ask your question in English, for "
    'example "What did he build at EPAM?" or "What are his core skills?"'
)
_FOREIGN_WORD_LIST = (
    # Spanish
    "qué que cuál cuáles dónde donde cómo como quién quien él es su sus los "
    "las una del por para tiene trabaja trabajó habilidades experiencia "
    "empresa cuántos "
    # French
    "quel quelle quels quelles est il où comment ses les des une dans avec "
    "travaille compétences expérience entreprise combien qui "
    # German
    "wie welche ist seine hat wo und der das mit arbeitet fähigkeiten "
    "erfahrung firma wer wieviel viele "
    # Portuguese / Italian
    "qual quais onde ele dele suas sono dove lui sue quali competenze "
    "esperienza "
    # Hinglish
    "kya hai hain kaha kahan kaun kaise unka uska unke uske usne unhone mein "
    "nahi aap batao bataiye kitne kitna kab karte kiya tha"
)
_ENGLISH_WORD_LIST = (
    "the is are was were what which who where how why when does did do he "
    "his him has have had at in of and for with about tell me can could you "
    "your skills skill work worked works experience projects project resume "
    "a an to on any much many years year company role built build know give "
    "show list"
)
FOREIGN_WORDS = frozenset(_FOREIGN_WORD_LIST.split())
ENGLISH_WORDS = frozenset(_ENGLISH_WORD_LIST.split())
_WORDS = re.compile(r"[^\W\d_]+")


def _mostly_non_latin(letters: list[str]) -> bool:
    """True when under half the letters are in the Latin alphabets."""
    latin = sum(char.isascii() or "À" <= char <= "ɏ" for char in letters)
    return latin / len(letters) < 0.5


def english_only_response(question: str) -> str | None:
    """ENGLISH_ONLY_ANSWER when the message is not in English, else None."""
    letters = [char for char in question if char.isalpha()]
    if not letters:
        return None
    if _mostly_non_latin(letters):
        return ENGLISH_ONLY_ANSWER
    words = [word.casefold() for word in _WORDS.findall(question)]
    foreign = sum(word in FOREIGN_WORDS for word in words)
    english = sum(word in ENGLISH_WORDS for word in words)
    return (
        ENGLISH_ONLY_ANSWER if foreign >= 2 and foreign > 2 * english else None
    )


# Short forms visitors type. Spelled out before the relevance check and the
# search: the keyword search needs every word to match ("exp" never matches
# "experience") and short forms embed poorly, so "summarize his exp" was
# refused as out of scope. Whole words only, any case.
_SHORT_FORMS = {
    "exp": "experience",
    "exps": "experiences",
    "expr": "experience",
    "yoe": "years of experience",
    "yrs": "years",
    "yr": "year",
    "edu": "education",
    "educ": "education",
    "qual": "qualification",
    "quals": "qualifications",
    "cert": "certification",
    "certs": "certifications",
    "certi": "certification",
    "proj": "project",
    "projs": "projects",
    "mgmt": "management",
    "mgr": "manager",
    "abt": "about",
    "pls": "please",
    "plz": "please",
    "ph": "phone",
    "ph no": "phone number",
    "mob": "mobile",
    "mob no": "mobile number",
    "tel": "telephone",
    "mail id": "email id",
    "info": "information",
    "techs": "technologies",
    "lang": "language",
    "langs": "languages",
    "uni": "university",
    "univ": "university",
    "grad": "graduation",
    "achv": "achievements",
    "acheivements": "achievements",
    "wat": "what",
    "wht": "what",
    "u": "you",
    "ur": "your",
}
# Whole words, any case. Not when followed by "." and a letter ("U.S.",
# "Ph.D."), an apostrophe ("u'd") or a hyphen ("U-Net"); not after a hyphen.
_SHORT_FORM_PATTERN = re.compile(
    r"(?<![\w-])("
    + "|".join(sorted(map(re.escape, _SHORT_FORMS), key=len, reverse=True))
    + r")\b"
    r"(?!\.\w|'|-)",
    re.IGNORECASE,
)

# Words that name a part of the resume. A short message (a keyword or a few
# words, such as "skills", "tech stack?", "edu", "current role") that names one
# is a resume question even when its words don't match the resume's text.
_RESUME_TOPIC_WORDS = frozenset(
    [
        "experience",
        "experiences",
        "exp",
        "work",
        "worked",
        "working",
        "job",
        "jobs",
        "role",
        "roles",
        "position",
        "designation",
        "title",
        "company",
        "companies",
        "employer",
        "employers",
        "organisation",
        "organization",
        "career",
        "skill",
        "skills",
        "skillset",
        "stack",
        "tools",
        "tool",
        "technologies",
        "technology",
        "tech",
        "languages",
        "language",
        "frameworks",
        "framework",
        "libraries",
        "projects",
        "project",
        "portfolio",
        "education",
        "degree",
        "degrees",
        "college",
        "university",
        "school",
        "qualification",
        "qualifications",
        "certification",
        "certifications",
        "certificate",
        "certificates",
        "certified",
        "achievements",
        "achievement",
        "awards",
        "award",
        "accomplishments",
        "summary",
        "overview",
        "profile",
        "resume",
        "cv",
        "background",
        "domain",
        "domains",
        "industry",
        "industries",
        "expertise",
        "specialization",
        "specialisation",
        "specialty",
        "strengths",
        "internship",
        "internships",
        "publications",
        "research",
        "leadership",
        "team",
        "teams",
        "agile",
        "clients",
        "client",
        "cloud",
        "aws",
        "azure",
        "gcp",
        "python",
        "ai",
        "ml",
        "llm",
        "llms",
        "genai",
        "rag",
        "graphrag",
        "agents",
        "agentic",
        "mcp",
        "langchain",
        "langgraph",
        "vision",
        "yolo",
        "contact",
        "contacts",
        "email",
        "phone",
        "mobile",
        "number",
        "linkedin",
        "github",
        "reach",
    ]
)
_MAX_TOPIC_QUERY_WORDS = 8
_TOPIC_SPELLING_CUTOFF = 0.8  # same closeness the stored-answer matching uses


def _topic_word(word: str) -> bool:
    """A resume-topic word, or a misspelling of one ("skils", "experiance")."""
    if word in _RESUME_TOPIC_WORDS:
        return True
    return len(word) >= 4 and bool(
        difflib.get_close_matches(
            word, _RESUME_TOPIC_WORDS, n=1, cutoff=_TOPIC_SPELLING_CUTOFF
        )
    )


def is_resume_topic_query(question: str) -> bool:
    """A short message that names a resume topic ("skills", "his tech stack"),
    even misspelled ("skils", "certifcations", "conatct")."""
    words = normalize_question(expand_short_forms(question)).split()
    return 0 < len(words) <= _MAX_TOPIC_QUERY_WORDS and any(
        _topic_word(word) for word in words
    )


def expand_short_forms(question: str) -> str:
    """ "summarize his exp" -> "summarize his experience"."""
    return _SHORT_FORM_PATTERN.sub(
        lambda match: _SHORT_FORMS[match.group(1).lower()], question
    )


def prepare_conversational_message(question: str) -> tuple[str, str | None]:
    question = expand_short_forms(question)
    cleaned_question = _GREETING_PREFIX.sub("", question, count=1).strip()
    lookup_text = cleaned_question or question
    response = (
        english_only_response(
            question
        )  # main.py checks first; kept for other callers
        or _SOCIAL_RESPONSES.get(normalize_question(lookup_text))
        or identity_response(lookup_text)
        or feedback_response(lookup_text)
        or combined_small_talk_response(question)
    )
    return cleaned_question or question, response


def is_conversation_summary_request(question: str) -> bool:
    normalized = normalize_question(question)
    return normalized in _SUMMARY_ALIASES or bool(
        _SUMMARY_REQUEST.fullmatch(normalized)
    )


def is_resume_summary_request(question: str) -> bool:
    return bool(
        _RESUME_SUMMARY_REQUEST.fullmatch(normalize_question(question))
    )


# "Give me his contact details", "how can I reach him?", "his email id",
# "phone number?", "linkedin". His email, phone, LinkedIn and GitHub are on the
# resume, so these are resume questions even when no resume word matches.
_CONTACT_REQUEST = re.compile(
    r"\b(contact(s|ed|ing)?( (details?|info(rmation)?|number|no))?|get in "
    r"touch|reach (out|him|priyojit|you)|connect with (him|priyojit|you)|e "
    r"?mail( (id|address))?|mail id|phone( (number|no))?|mobile( "
    r"(number|no))?|cell( number)?|whats ?app|call (him|priyojit|you)|linked "
    r"?in|git ?hub)\b"
)


def is_contact_request(question: str) -> bool:
    return bool(_CONTACT_REQUEST.search(normalize_question(question)))


def is_resume_overview_request(question: str) -> bool:
    normalized = normalize_question(question)
    return bool(
        _PROFILE_OVERVIEW_REQUEST.fullmatch(normalized)
    ) or is_resume_summary_request(question)


def agent_question(question: str) -> str:
    """The text sent to the agent: resume-summary requests become an explicit,
    citation-required overview question; everything else is passed unchanged.
    """
    return (
        OVERVIEW_AGENT_QUESTION
        if is_resume_summary_request(question)
        else question
    )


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


def _is_final_answer(message: Any, text: str) -> bool:
    """An AI message with text and no tool calls: the turn's answer."""
    return bool(
        getattr(message, "type", None) == "ai"
        and text
        and not getattr(message, "tool_calls", None)
    )


def _answered_turns(
    messages: Sequence[Any],
) -> list[tuple[str, str, dict[str, int]]]:
    """Each answered question, its answer, and the pages its tools cited,
    redacted, oldest first."""
    turns: list[tuple[str, str, dict[str, int]]] = []
    current_question: str | None = None
    current_sources: dict[str, int] = {}
    for message in messages:
        message_type = getattr(message, "type", None)
        text = _message_text(getattr(message, "content", None)).strip()
        if message_type == "human":
            current_question = redact_sensitive_text(text)
            current_sources = {}
        elif not current_question:
            continue
        elif message_type == "tool":
            current_sources.update(
                (source_id, int(page))
                for source_id, page in _TOOL_SOURCE.findall(text)
            )
        elif _is_final_answer(message, text):
            turns.append(
                (
                    current_question,
                    redact_sensitive_text(text),
                    current_sources.copy(),
                )
            )
            current_question = None
            current_sources = {}
    return turns


def _renumber_citations(
    answer: str,
    turn_sources: dict[str, int],
    summary_sources: list[dict[str, int | str]],
) -> str:
    """Renumber the answer's citations to follow on from summary_sources,
    adding each cited page there; citations without a page are left."""
    for source_id in dict.fromkeys(_SOURCE_CITATION.findall(answer)):
        page = turn_sources.get(source_id)
        if page is None:
            continue
        replacement = f"S{len(summary_sources) + 1}"
        summary_sources.append(
            {
                "id": replacement,
                "page": page,
                "url": f"/api/resume/page/{page}",
            }
        )
        answer = answer.replace(f"[{source_id}]", f"[{replacement}]")
    return answer


def summarize_conversation(
    messages: Sequence[Any],
) -> tuple[str, list[dict[str, int | str]]]:
    turns = _answered_turns(messages)
    if not turns:
        no_history = (
            "We haven't discussed any resume questions yet. Ask me about "
            "Priyojit's experience, projects, or technical skills."
        )
        return no_history, []

    summary_lines = ["Here's a quick recap of our conversation:"]
    summary_sources: list[dict[str, int | str]] = []
    for question, original_answer, turn_sources in turns[-3:]:
        answer = _renumber_citations(
            " ".join(original_answer.split()), turn_sources, summary_sources
        )
        summary_lines.append(f"- You asked: {question}")
        summary_lines.append(
            f"  We covered: {_shorten_summary_answer(answer)}"
        )

    return "\n".join(summary_lines), summary_sources
