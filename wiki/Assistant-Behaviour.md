# Assistant behaviour

| Question type | Response |
| --- | --- |
| About the resume | Answer grounded in the resume, with page citations such as `[S1]` that open the PDF page |
| Follow-up ("what about before that?") | Retried with the previous question as context |
| Greeting or thanks | Short friendly reply |
| Suggested question or "summarize the resume" | Stored, cited answer served instantly, without the model; doesn't use a session question |
| Beyond the resume (Forward Deployed Engineer, side projects, integration layers…) | Stored answer with details Priyojit shared, labelled as not from the resume |
| Tech lead, team management, agile, sprint planning, RFP/RFQ process | Stored answer: 1.5 years as a tech lead managing teams of 7+, labelled as not from the resume |
| Notice period or joining date | "60 days, negotiable", plus a pointer to the contact form and LinkedIn |
| Misspelled question | Corrected against the FAQ vocabulary first; the model also answers what the visitor clearly meant |
| Salary, compensation, job switch, other personal topics | "Priyojit is the right person to answer this, not me. For salary, compensation and other personal details, please connect with him directly…" |
| Unrelated to the resume | Fixed refusal |
| Fact the resume doesn't contain | Says it isn't in the resume |
| Jailbreak, SQL injection, prompt extraction | Blocked |

The answer streams token by token. A collapsible **Agent thought process** shows
the stages: guardrails, scope, cache, search, evidence, draft, verify.

## Limits

| Limit | Value | Message |
| --- | --- | --- |
| Per session | 5 questions | "Unfortunately the number of calls for this session has expired, you can try with a new session or call Priyojit and get more details" |
| Site-wide per day | 50 model calls, resets 12:00 AM IST | The chatbot goes to sleep and shows the reset time in IST |
| OpenRouter free quota exhausted | Resets 00:00 UTC (5:30 AM IST) | Same, with 5:30 AM IST |
| Server memory high | HTTP 429, retry after 30 s | "Unfortunately, the assistant is handling more requests than this small server can take right now. Your question was not counted…" with a countdown |

Cache hits, FAQ answers and refusals don't use the daily budget.
