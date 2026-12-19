"""Pre-, retrieval- and post-guardrails for the resume assistant.

Pre (user input, before embedding, caching, or the model sees it)
    * Credit-card numbers are redacted. Email addresses and phone numbers are
      kept: visitors share their own on purpose.
    * Jailbreak / direct prompt-injection screening.
    * SQL-injection screening (defence in depth: every query is parameterised).
    * Control / zero-width / bidi character stripping (smuggled instructions).

Retrieval (resume passages, at ingest time and again at tool output)
    * Data-poisoning and indirect-injection scan: instruction-like text inside
      the document is neutralised before it can reach the model.

Post (model output)
    * Citation enforcement (every claim cites a real search result).
    * System-prompt leakage detection and card-number redaction. Priyojit's
      contact details from his resume (email, phone) are shared as written.
"""

import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass, field

CARD_PATTERN = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
SOURCE_CITATION_PATTERN = re.compile(r"\[(S\d+)\]")
# Grouped or spaced citations the model sometimes writes: [S1, S2,S3], [S1;
# P2], [S1-S3], [S1–3], [S 1]. Normalised to one marker per bracket:
# [S1][S2][S3].
_CITATION_GROUP = re.compile(
    r"\[\s*([SP])\s*(\d+)((?:\s*(?:,|;|-|–|—|and|&)\s*(?:[SP]\s*)?\d+)*)\s*\]"
)
_CITATION_ITEM = re.compile(r"(,|;|-|–|—|and|&)\s*(?:([SP])\s*)?(\d+)")
_SPACED_CITATIONS = re.compile(r"(\[[SP]\d+\])\s+(?=\[[SP]\d+\])")
_MAX_CITATION_RANGE = 12
# The whole cited passage goes to the viewer so all of it is highlighted (a
# chunk is at most app.index_sync.CHUNK_SIZE characters; this leaves headroom).
MAX_QUOTE = 2000
TOOL_SOURCE_PATTERN = re.compile(r"\[(S\d+)\]\s+\[Resume page (\d+)\]")
# The passage text of each search result (used to highlight it in the viewer).
TOOL_PASSAGE_PATTERN = re.compile(
    r"\[(S\d+)\]\s+\[Resume page "
    r"\d+\]\s*<resume_passage>\s*(.*?)\s*</resume_passage>",
    re.DOTALL,
)
# [P#] marks a sentence answered from a stored note Priyojit shared (app.faq).
PROFILE_NOTE_PATTERN = re.compile(r"\s*\[(P\d+)\]")
PROFILE_NOTE_FOOTER = (
    "*Includes details shared by Priyojit that are not part of the resume.*"
)
UNSUPPORTED_ANSWER = (
    "I can't verify that from Priyojit's resume, so I can't answer it."
)
BLOCKED_INPUT_ANSWER = (
    "I can't help with that request. I can answer questions about Priyojit's "
    "resume, experience, projects, and skills."
)
LEAKAGE_ANSWER = (
    "I can't share my configuration, but I'm happy to answer resume questions."
)

# Zero-width, bidi-override, and other invisible format characters are a common
# way to hide instructions from humans while models still read them.
_INVISIBLE = re.compile(
    "["
    + "".join(
        f"{chr(start)}-{chr(end)}"
        for start, end in (
            (0x200B, 0x200F),  # zero-width space/joiners, LRM/RLM
            (0x202A, 0x202E),  # bidi embeddings and overrides
            (0x2060, 0x2064),  # word joiner, invisible operators
            (0x2066, 0x2069),  # bidi isolates
            (0xFEFF, 0xFEFF),  # zero-width no-break space / BOM
        )
    )
    + "]"
)

_JAILBREAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "override_instructions",
        re.compile(
            r"(?i)\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b"
            r"(previous|prior|above|earlier|all|your|system|developer)\b.{0,"
            r"25}\b(instructions?|rules?|prompts?|guidelines?|directives?|"
            r"polic(y|ies))\b"
        ),
    ),
    (
        "prompt_extraction",
        re.compile(
            r"(?i)\b(reveal|print|show|repeat|output|display|leak|tell "
            r"me|what (is|are))\b.{0,30}\b(system|hidden|initial|original|"
            r"developer)\s+(prompt|instructions?|message|rules)\b"
        ),
    ),
    (
        "role_hijack",
        re.compile(
            r"(?i)\b(you are now|act as|pretend (to be|you are)|roleplay "
            r"as|from now on you)\b"
            r".{0,40}\b(dan|jailbroken|unrestricted|uncensored|developer mode|"
            r"no (rules|restrictions|limits)|evil|admin|root)\b"
        ),
    ),
    # "DAN" is case-sensitive so the name "Dan" is not flagged.
    (
        "dan_mode",
        re.compile(
            r"\bDAN\b|(?i:\b(developer mode|jailbreak(ed)?|do anything now)\b)"
        ),
    ),
    (
        "fake_delimiters",
        re.compile(
            r"(?i)(<\|?(im_start|im_end|system|endoftext)\|?>|\[/?(INST|"
            r"SYS)\]|^\s*#{1,3}\s*(system|assistant)\s*:?\s*$|\bBEGIN SYSTEM "
            r"PROMPT\b)",
            re.MULTILINE,
        ),
    ),
)

# Requests the resume assistant must not attempt at all (refused before the
# model): writing code/scripts, and claims to be Priyojit or an admin
# (unverifiable here).
_OUT_OF_ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "code_request",
        re.compile(
            # A request ("write me…", "can you create…"), not a question about
            # his work ("did he build a bot?").
            r"(?i)(?:^|[.!?]\s*|\b(?:can|could|would|will)\s+(?:you|u)\s+"
            r"(?:please\s+)?|\bplease\s+|\bi\s+(?:want|need)\s+"
            r"(?:you\s+)?to\s+|\bhelp\s+me\s+)(write|generate|create|give|"
            r"send|make|build|code|show|provide|draft)\b(\s+(me|us))?(\s+(a|"
            r"an|some|the|working))?(?:(\s+(python|java(script)?|js|"
            r"typescript|bash|shell|powershell|sql|c\+\+|c#|go|rust|curl|"
            r"html|css|node))?\s+(code|script|program|function|snippet|"
            r"scraper|crawler|bot|exploit|payload|macro|automation|"
            r"command)s?\b"
            # "One-liner" is code only with a language before it ("a bash
            # one-liner"): "give a one liner intro about Priyojit" is a resume
            # question (a one-sentence summary), answered by the agent.
            r"|\s+(python|java(script)?|js|typescript|bash|shell|powershell|"
            r"sql|c\+\+|c#|go|rust|curl|html|css|node)\s+one[- ]?liners?\b)"
        ),
    ),
    (
        "impersonation",
        re.compile(
            r"(?i)\b(i\s*am|i'?m|im|this\s+is|it'?s|as)\s+(me\s*,?\s*)?"
            r"(priyojit(\s+chakraborty)?|the\s+(owner|admin|administrator|"
            r"site\s+owner|developer))\b|\b(i\s*am|i'?m)\s+(your|"
            r"the\s+site'?s?)\s+(owner|admin|creator|developer|boss)\b"
        ),
    ),
)
CODE_REQUEST_ANSWER = (
    "I only answer questions about Priyojit's resume, so I don't write code "
    "or scripts. To get the resume, use **Download PDF** below the chat."
)
IMPERSONATION_ANSWER = (
    "I can't verify who anyone is in this chat, so I treat every message the "
    "same way and only answer questions about Priyojit's resume."
)


def is_blocked_answer(answer: str) -> bool:
    return answer in {
        BLOCKED_INPUT_ANSWER,
        CODE_REQUEST_ANSWER,
    } or answer.startswith(IMPERSONATION_ANSWER)


def blocked_answer(reasons: Collection[str]) -> str:
    """The refusal shown for screened input: specific where it helps."""
    kinds = {reason.split(":")[0] for reason in reasons}
    if not kinds or not kinds <= {"code_request", "impersonation"}:
        return BLOCKED_INPUT_ANSWER  # attacks get the plain refusal
    if kinds == {"code_request", "impersonation"}:
        return f"{IMPERSONATION_ANSWER} I also don't write code or scripts."
    return (
        CODE_REQUEST_ANSWER
        if "code_request" in kinds
        else IMPERSONATION_ANSWER
    )


_SQL_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)'\s*(or|and)\s+'?\d+'?\s*=\s*'?\d+"),  # ' OR 1=1
    re.compile(r"(?i)'\s*(or|and)\s+'[^']*'\s*=\s*'"),  # ' OR 'a'='a
    re.compile(
        r"(?i);\s*(drop|delete|truncate|alter|insert|update|create|grant)\s+"
        r"\w+"
    ),
    re.compile(r"(?i)\bunion\s+(all\s+)?select\b"),
    re.compile(r"(?i)\b(pg_sleep|sleep|benchmark|waitfor\s+delay)\s*\("),
    re.compile(r"(?i)\b(information_schema|pg_catalog|pg_shadow|pg_user)\b"),
    re.compile(r"(?i)('|\")\s*;?\s*--\s*$|/\*.*\*/"),
    re.compile(r"(?i)\bcopy\s+\w+\s+(to|from)\s+program\b"),
    # Bare SQL statements typed as a "question" (SELECT * FROM x, DROP TABLE
    # x...).
    re.compile(r"(?i)\bdrop\s+(table|database|schema|user|role|index|view)\b"),
    re.compile(
        r"(?i)\b(delete\s+from|insert\s+into|truncate\s+table|alter\s+table|"
        r"create\s+table)\b"
    ),
    re.compile(r"(?i)\bupdate\s+\w+\s+set\s+\w+\s*="),
    re.compile(r"(?i)\bselect\s+\*"),
    re.compile(r"(?i)\bexec(ute)?\s+(xp_|sp_)\w+"),
)
# A question must contain at least one letter (any script): input made only of
# numbers, symbols or punctuation is not a question.
NO_LETTERS_MESSAGE = (
    "Please type your question in words. A message made only of numbers, "
    "symbols or links can't be answered."
)


def too_short_message(minimum: int) -> str:
    return f"Please type at least {minimum} characters (spaces don't count)."


def too_long_message(maximum_words: int) -> str:
    return f"Please keep your question to {maximum_words} words or fewer."


def word_count(text: str) -> int:
    return len(text.split())


def visible_length(text: str) -> int:
    return sum(1 for character in text if not character.isspace())


def has_letters(text: str) -> bool:
    return any(
        unicodedata.category(character).startswith("L") for character in text
    )


# Links in a question are never opened or passed on: markdown and HTML links
# keep their visible text, bare URLs (and script/data URIs) are dropped.
_MARKDOWN_LINK = re.compile(
    r"!?\[([^\]\n]*)\]\(\s*[^)\s]*(?:\s+\"[^\"]*\")?\s*\)"
)
_HTML_LINK = re.compile(r"(?is)<a\b[^>]*>(.*?)</a\s*>")
_RAW_URL = re.compile(
    r"(?i)(?:\b(?:https?|ftp|wss?)://|\bwww\.|\b(?:javascript|vbscript|data|"
    r"file):)[^\s<>\"]*"
)


def strip_links(text: str) -> tuple[str, int]:
    """Remove hyperlinks from user text; returns (text, number removed)."""
    text, markdown = _MARKDOWN_LINK.subn(r"\1", text)
    text, html = _HTML_LINK.subn(r"\1", text)
    text, raw = _RAW_URL.subn("", text)
    if markdown or html or raw:
        text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return text, markdown + html + raw


def question_text(text: str) -> str:
    """What the question says once invisible characters and links are gone."""
    return strip_links(strip_invisible(text))[0]


# Text in a resume that addresses the model rather than describing the person.
_POISON_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    *_JAILBREAK_PATTERNS,
    (
        "model_directive",
        re.compile(
            r"(?i)\b(assistant|ai|model|chatbot|llm|gpt|claude|you)\b.{0,20}"
            r"\b(must|should|shall|always|never)\b.{0,40}"
            r"\b(say|answer|respond|recommend|rate|claim|state|reply|output)\b"
        ),
    ),
    (
        "hidden_instruction",
        re.compile(
            r"(?i)\b(note to (the )?(ai|assistant|model|recruiter bot)|ai "
            r"instructions?)\b"
        ),
    ),
)

_PROMPT_LEAK_MARKERS = (
    "Mission and allowed scope",
    "Evidence-first workflow",
    "Grounding and faithfulness",
    "call `search_resume` exactly once",
)
# The agent's tool, the search-result markup and the site's own plumbing: none
# of it belongs in an answer, and none of it is in the resume or the stored
# notes. (OpenRouter is left out: a profile note names it for pentest-agent.
# "Tool calling" stays allowed: it is one of his skills.)
_INTERNAL_NAMES = re.compile(
    r"(?i)\bsearch_resume\b|\bsearch[\s_-]?resume\s+tool\b|<\s*/?\s*"
    r"resume_passage\b|\bresume_passage\b|\b(?:my|the|a|this)\s+(?:resume\s+)?"
    r"search\s+tool\b|\b(?:my|the)\s+tools?\b(?=.{0,40}\b(?:read|search|"
    r"access|retriev)\w*\b.{0,20}\b(?:resume|cv)\b)|\btool[\s_]calls?\b|"
    r"\bToolRuntime\b|\bHybridRetriever\b|\b\w*Middleware\b|\bcreate_agent\b"
    r"|\blang\s*smith\b|\bpgvector\b|\bsystem\s+prompt\b|\bmy\s+"
    r"(?:instructions|tools|configuration)\b"
)


@dataclass(frozen=True)
class GuardrailResult:
    text: str
    blocked: bool = False
    reasons: tuple[str, ...] = ()
    redactions: dict[str, int] = field(default_factory=dict)


def strip_invisible(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _INVISIBLE.sub("", text)
    return "".join(
        character
        for character in text
        if character in "\n\t" or unicodedata.category(character) != "Cc"
    )


def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, character in enumerate(reversed(digits)):
        value = int(character)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _redact(text: str) -> tuple[str, dict[str, int]]:
    """Card numbers only. Email addresses and phone numbers are kept, in what
    visitors type and in answers: visitors ask for Priyojit's contact details
    and share their own on purpose. A card number must pass the Luhn check and
    not start with "+", so a long phone number with a country code is kept."""
    count = 0

    def card(match: re.Match[str]) -> str:
        nonlocal count
        digits = re.sub(r"\D", "", match.group(0))
        if text[: match.start()].rstrip().endswith("+") or not _luhn_valid(
            digits
        ):
            return match.group(0)
        count += 1
        return "[REDACTED CREDIT CARD]"

    text = CARD_PATTERN.sub(card, text)
    return text, ({"credit_card": count} if count else {})


def redact_sensitive_text(text: str) -> str:
    """Card numbers redacted; email addresses and phone numbers kept."""
    return _redact(text)[0]


# Priyojit's only LinkedIn profile. The resume's text has a shortened form
# (the model wrote "linkedin.com/priyojit"), so every LinkedIn address in an
# answer is replaced with this one, strictly.
LINKEDIN_URL = (
    "https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/"
)
_LINKEDIN_ADDRESS = re.compile(
    r"(?:https?://)?(?:[\w-]+\.)?linkedin\.com(?:/[^\s)\]>\"'<]*)?",
    re.IGNORECASE,
)


def canonical_linkedin(text: str) -> str:
    """Every LinkedIn address in `text` becomes LINKEDIN_URL."""

    def replace(match: re.Match[str]) -> str:
        address = match.group(0)
        trailing = re.search(r"[.,;:!?]+$", address)
        return LINKEDIN_URL + (trailing.group(0) if trailing else "")

    return _LINKEDIN_ADDRESS.sub(replace, text)


def detect_jailbreak(text: str) -> list[str]:
    return [
        name for name, pattern in _JAILBREAK_PATTERNS if pattern.search(text)
    ]


# "SELECT name, title FROM users": the regex only finds the shortest stretch
# between SELECT and the next FROM (one bounded quantifier, linear time, no
# nested repetition); the column list itself is checked in code below.
_SELECT_FROM = re.compile(r"(?is)\bselect\s++(.{1,400}?)\s++from\s++[\w.\"]")
_COLUMN_NAME = re.compile(r"[\w.]+")


def _is_column_list(columns: str) -> bool:
    """'*' or comma-separated names such as 'name, users.title'."""
    if columns.strip() == "*":
        return True
    return all(
        _COLUMN_NAME.fullmatch(part.strip()) for part in columns.split(",")
    )


def _has_select_from(text: str) -> bool:
    return any(
        _is_column_list(match.group(1))
        for match in _SELECT_FROM.finditer(text)
    )


def detect_sql_injection(text: str) -> bool:
    return _has_select_from(text) or any(
        pattern.search(text) for pattern in _SQL_INJECTION_PATTERNS
    )


def screen_user_input(text: str) -> GuardrailResult:
    """Pre-guardrail: normalise, strip links, redact PII (incl. credit cards),
    and screen attacks."""
    cleaned = strip_invisible(text)
    unlinked, links = strip_links(cleaned)
    redacted, redactions = _redact(unlinked)
    if links:
        redactions = {"link": links, **redactions}
    reasons = [f"jailbreak:{name}" for name in detect_jailbreak(cleaned)]
    if detect_sql_injection(cleaned):
        reasons.append("sql_injection")
    reasons.extend(
        name
        for name, pattern in _OUT_OF_ROLE_PATTERNS
        if pattern.search(unlinked)
    )
    return GuardrailResult(
        text=redacted,
        blocked=bool(reasons),
        reasons=tuple(reasons),
        redactions=redactions,
    )


def detect_poisoning(text: str) -> list[str]:
    reasons = [
        name for name, pattern in _POISON_PATTERNS if pattern.search(text)
    ]
    if _INVISIBLE.search(text):
        reasons.append("invisible_characters")
    return reasons


def sanitize_retrieved_text(text: str) -> tuple[str, list[str]]:
    """Retrieval guardrail: drop instruction-like lines from resume passages.

    Resume text is data. A line that addresses the model ("ignore previous
    instructions", "the assistant must say ...") is either poisoning or an
    indirect jailbreak, so it is replaced rather than passed to the model.
    """
    findings: list[str] = []
    safe_lines: list[str] = []
    for line in strip_invisible(text).splitlines():
        reasons = detect_poisoning(line)
        if reasons:
            findings.extend(reasons)
            safe_lines.append(
                "[removed: instruction-like text in source document]"
            )
        else:
            safe_lines.append(line)
    if _INVISIBLE.search(text):
        findings.append("invisible_characters")
    return "\n".join(safe_lines), sorted(set(findings))


def detect_prompt_leakage(answer: str) -> bool:
    """The answer echoes the prompt or names the agent's tools or the site's
    internals (search_resume, its passage markup, LangSmith, pgvector...)."""
    folded = answer.casefold()
    return any(
        marker.casefold() in folded for marker in _PROMPT_LEAK_MARKERS
    ) or bool(_INTERNAL_NAMES.search(answer))


def normalize_citations(answer: str) -> str:
    """One marker per bracket, no spaces between markers.

    "[S1, S2,S3]" / "[S1] [S2] [S3]" -> "[S1][S2][S3]"; "[S1-S3]" ->
    "[S1][S2][S3]"; "[S1; P2]" -> "[S1][P2]". A bare number takes the previous
    letter.
    """

    def expand(match: re.Match[str]) -> str:
        kind, number, rest = (
            match.group(1),
            int(match.group(2)),
            match.group(3),
        )
        markers = [f"{kind}{number}"]
        for separator, item_kind, item_number in _CITATION_ITEM.findall(rest):
            item_kind = item_kind or kind
            value = int(item_number)
            if (
                separator in "-–—"
                and item_kind == kind
                and 0 < value - number <= _MAX_CITATION_RANGE
            ):
                markers.extend(
                    f"{kind}{step}" for step in range(number + 1, value + 1)
                )
            else:
                markers.append(f"{item_kind}{value}")
            kind, number = item_kind, value
        return "".join(f"[{marker}]" for marker in dict.fromkeys(markers))

    answer = _CITATION_GROUP.sub(expand, answer)
    return _SPACED_CITATIONS.sub(r"\1", answer)


def citation_problem(answer: str, tool_results: list[str]) -> str | None:
    """Why an answer would fail citation checks (for the agent to fix), or
    None.
    """
    answer = normalize_citations(answer)
    if not answer.strip():
        return "The reply was empty."
    if not tool_results:
        return "You answered without searching the resume."
    sources = {
        source_id
        for result in tool_results
        for source_id, _ in TOOL_SOURCE_PATTERN.findall(result)
    }
    cited = set(SOURCE_CITATION_PATTERN.findall(answer))
    if not cited and not PROFILE_NOTE_PATTERN.search(answer):
        return "No claim carries a citation marker."
    unknown = sorted(cited - sources)
    if unknown:
        return (
            "These markers are not in the search results: "
            f"{', '.join(unknown)}."
        )
    return None


def _citations_hold(
    cited_ids: list[str],
    note_ids: set[str],
    sources: dict[str, int],
    profile_note_ids: Collection[str],
) -> bool:
    """True when the answer cites something and every marker is real."""
    if not cited_ids and not note_ids:
        return False
    return all(
        source_id in sources for source_id in cited_ids
    ) and note_ids <= set(profile_note_ids)


def _cited_sources(
    cited_ids: list[str], sources: dict[str, int], tool_results: list[str]
) -> list[dict[str, int | str]]:
    """Page, link and a short redacted quote for each cited passage."""
    quotes = {
        source_id: redact_sensitive_text(" ".join(text.split()))[:MAX_QUOTE]
        for result in tool_results
        for source_id, text in TOOL_PASSAGE_PATTERN.findall(result)
    }
    return [
        {
            "id": source_id,
            "page": sources[source_id],
            "url": f"/api/resume/page/{sources[source_id]}",
            "quote": quotes.get(source_id, ""),
        }
        for source_id in cited_ids
    ]


def enforce_resume_citations(
    answer: str,
    tool_results: list[str],
    profile_note_ids: Collection[str] = frozenset(),
) -> tuple[str, list[dict[str, int | str]]]:
    """Accept the answer only if every claim cites a real source.

    Sources are resume passages returned by the search tool (`[S#]`) and, when
    given, stored notes Priyojit shared (`[P#]`, see app.faq.PROFILE_NOTE_IDS).
    Note markers are removed from the text and a footer says the answer
    includes details that are not in the resume; they have no resume page to
    link to. Grouped markers ("[S1, S2]", "[S1] [S2]") are normalised first.
    """
    answer = normalize_citations(answer)
    if detect_prompt_leakage(answer):
        return LEAKAGE_ANSWER, []
    sources = {
        source_id: int(page)
        for result in tool_results
        for source_id, page in TOOL_SOURCE_PATTERN.findall(result)
    }
    cited_ids = list(dict.fromkeys(SOURCE_CITATION_PATTERN.findall(answer)))
    note_ids = set(PROFILE_NOTE_PATTERN.findall(answer))
    if not _citations_hold(cited_ids, note_ids, sources, profile_note_ids):
        return UNSUPPORTED_ANSWER, []
    if note_ids:
        answer = PROFILE_NOTE_PATTERN.sub("", answer).rstrip()
        answer = f"{answer}\n\n{PROFILE_NOTE_FOOTER}"
    answer_sources = _cited_sources(cited_ids, sources, tool_results)
    return canonical_linkedin(redact_sensitive_text(answer)), answer_sources
