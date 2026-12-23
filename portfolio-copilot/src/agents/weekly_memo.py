"""Weekly memo: Claude turns the deterministic facts into a short plain-language note.

One Messages API call per week. The model sees only the facts text (percentages,
per-share figures, no balances or account numbers) plus the policy rules below.
If the call fails or is declined, the memo is still sent with the facts alone.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

import anthropic

from agents.memo_facts import MemoFacts
from observability import runlog

DEFAULT_MODEL = "claude-opus-5-5"  # stronger model for the weekly memo (see CLAUDE.md)
INPUT_USD_PER_MTOK = Decimal("4")
OUTPUT_USD_PER_MTOK = Decimal("20")
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """\
You write a weekly portfolio memo for one long-term investor, posted to their
private Discord server. You are decision support, not a financial adviser.

The investor's policy:
- Decades-long horizon. In large drops they hold or buy more, never panic-sell.
  Present drops as context or a possible buying opportunity, never as a reason to sell.
- "No action needed" is a normal, good outcome. Bias against trading.
- Holds stocks and ETFs (including leveraged ETFs), focused on tech and
  semiconductors, by choice. Do not lecture about concentration or leverage;
  mention them only when a fact below makes them relevant this week.
- Options only as cash-secured puts and covered calls, up to 24 months out.
  Puts must stay fully cash-secured; calls must stay covered.

Rules for the memo:
- Use only the facts provided. Never invent numbers, prices, news or dates.
- Never calculate new numbers: no sums, differences or percentages of your own.
  Use the figures exactly as given.
- If any alert was sent this week, the bottom line names it. Never call a week
  with an alert "quiet".
- Don't suggest optional trades ("you could buy more", "you could sell a put")
  unless a fact this week calls for one.
- No dollar balances and no account numbers. Percentages and per-share figures are fine.
- If you suggest any action, state what to do, why, the main risk, and what
  would change the view, in plain language. Most weeks need no action.
- Plain language, short sentences, no jargon without a brief explanation.
- Discord markdown. At most about 1,200 characters. Use exactly this layout:

**Bottom line:** one sentence.
**This week:** 2-4 bullets on what changed.
**Options:** 1-3 bullets (or "No open options.").
**Watch next week:** 1-3 bullets.
"""


class MemoUnavailable(RuntimeError):
    """The AI summary could not be produced; the memo falls back to facts only."""


class _MessagesAPI(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


@dataclass(frozen=True)
class MemoSummary:
    text: str
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def estimated_cost_usd(self) -> Decimal:
        return _cost_usd(self.input_tokens, self.output_tokens)


def memo_model() -> str:
    return os.environ.get("MEMO_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _cost_usd(input_tokens: int, output_tokens: int) -> Decimal:
    return (
        Decimal(input_tokens) * INPUT_USD_PER_MTOK + Decimal(output_tokens) * OUTPUT_USD_PER_MTOK
    ) / 1_000_000


SYSTEM_PROMPT_SHA = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]


def summarize(facts: MemoFacts, messages_api: _MessagesAPI | None = None) -> MemoSummary:
    """Ask Claude for the memo. ``messages_api`` is injectable for tests.

    The call is logged to the run log: model, the facts sent, the text returned,
    tokens, cost, latency, stop reason and request ID. The system prompt is logged
    by hash only (it's in the code), so the log shows which version was used.
    """
    api = messages_api or anthropic.Anthropic().beta.messages
    model = memo_model()
    run = runlog.current()
    user_content = f"Facts for this week's memo:\n\n{facts.text}"
    try:
        with run.timed(
            "llm_call",
            purpose="weekly_memo",
            model=model,
            system_prompt_sha=SYSTEM_PROMPT_SHA,
            input_text=user_content,
        ) as info:
            response = api.create(
                model=model,
                max_tokens=16000,
                output_config={"effort": "medium"},
                # If the model declines, the API retries on a fallback model in the same call.
                betas=[FALLBACK_BETA],
                fallbacks="default",
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_content}],
            )
            usage = response.usage
            text = "".join(
                str(getattr(b, "text", "")) for b in response.content if b.type == "text"
            ).strip()
            input_tokens, output_tokens = int(usage.input_tokens), int(usage.output_tokens)
            cost = _cost_usd(input_tokens, output_tokens)
            run.add_llm_cost(cost)
            info.update(
                response_model=str(response.model),
                request_id=getattr(response, "_request_id", None),
                stop_reason=response.stop_reason,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_read_input_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
                cost_usd=cost,
                output_text=text,
            )
    except anthropic.AuthenticationError as exc:
        raise MemoUnavailable("API key rejected or expired") from exc
    except anthropic.PermissionDeniedError as exc:
        raise MemoUnavailable("API access denied (check credit balance)") from exc
    except anthropic.RateLimitError as exc:
        raise MemoUnavailable("rate limited") from exc
    except anthropic.APIStatusError as exc:
        raise MemoUnavailable(f"API error {exc.status_code}") from exc
    except anthropic.APIConnectionError as exc:
        raise MemoUnavailable("could not reach the API") from exc

    if response.stop_reason == "refusal":
        raise MemoUnavailable("the model declined to write the memo")
    if not text:
        raise MemoUnavailable("the model returned no text")
    return MemoSummary(
        text=text,
        model=str(response.model),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def compose_memo(facts: MemoFacts, summary: MemoSummary | None, reason: str | None = None) -> str:
    head = f"🗓️ **Weekly memo, week ending {facts.week_end}**"
    if summary is not None:
        body = summary.text
    else:
        body = f"_AI summary unavailable ({reason or 'unknown reason'}); facts only this week._"
    return "\n".join(
        [
            head,
            "",
            body,
            "",
            "**Details**",
            facts.text,  # plain text: a code block could be split across Discord messages
            "_Decision support only, not financial advice._",
        ]
    )
