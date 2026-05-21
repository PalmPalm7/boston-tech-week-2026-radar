"""Heat + scarcity scoring.

Heat (how hot an event is right now):
    - capacity_pressure  = going / capacity  (if both known)
    - rsvp_velocity      = delta(going) over recent snapshots, normalized
    - absolute_size      = log-scaled going count for capacity-unknown events

Scarcity (how exclusive / high-pull the event is):
    - host_prominence    = log-scaled LinkedIn follower aggregate across hosts
    - backer_signal      = keyword hits for tier-1 funds / co's (a16z, YC, OpenAI, ...)
    - exclusivity_language = invite-only, application required, limited to N, etc.
    - llm_qualitative    = Claude Haiku reads the description and rates 0-100

Composite = 0.5 * heat + 0.5 * scarcity

The Claude call uses prompt caching on a system prompt so repeated calls within
the same scrape are cheap. We score in small batches (one event per request)
for clean rate-limit behavior.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import datetime, timedelta, timezone

from anthropic import AsyncAnthropic
from anthropic.types import TextBlock

from .models import Event, RsvpSnapshot, ScoreBreakdown, Scoring

log = logging.getLogger(__name__)

# Tier-1 backer / accelerator / lab keywords. Match is case-insensitive,
# whole-word-ish. Tuned for Boston tech week 2026 sponsor landscape.
BACKER_KEYWORDS: dict[str, float] = {
    "a16z": 1.0,
    "andreessen horowitz": 1.0,
    "sequoia": 0.95,
    "founders fund": 0.9,
    "benchmark": 0.85,
    "accel": 0.85,
    "kleiner perkins": 0.85,
    "khosla": 0.85,
    "general catalyst": 0.85,
    "lightspeed": 0.85,
    "index ventures": 0.8,
    "greylock": 0.8,
    "bessemer": 0.8,
    "y combinator": 0.95,
    "yc ": 0.7,
    "techstars": 0.6,
    "openai": 0.95,
    "anthropic": 0.95,
    "google deepmind": 0.9,
    "deepmind": 0.9,
    "nvidia": 0.85,
    "meta ai": 0.8,
    "microsoft research": 0.8,
    "mit csail": 0.8,
    "harvard": 0.7,
    "mit ": 0.7,
    "stanford": 0.7,
    "perplexity": 0.7,
    "cursor": 0.7,
    "scale ai": 0.7,
}

EXCLUSIVITY_PATTERNS: list[tuple[re.Pattern[str], float]] = [
    (re.compile(r"\binvite[- ]only\b", re.IGNORECASE), 1.0),
    (re.compile(r"\bby invitation\b", re.IGNORECASE), 1.0),
    (re.compile(r"\bapplication required\b", re.IGNORECASE), 0.9),
    (re.compile(r"\bapply to attend\b", re.IGNORECASE), 0.9),
    (re.compile(r"\bcurated\b", re.IGNORECASE), 0.6),
    (re.compile(r"\blimited to (\d+)\b", re.IGNORECASE), 0.85),
    (re.compile(r"\b(\d+)\s+seats?\b", re.IGNORECASE), 0.7),
    (re.compile(r"\bwaitlist\b", re.IGNORECASE), 0.5),
    (re.compile(r"\bvetted\b", re.IGNORECASE), 0.6),
    (re.compile(r"\bfounders? only\b", re.IGNORECASE), 0.8),
    (re.compile(r"\bvc only\b", re.IGNORECASE), 0.7),
]

CLAUDE_MODEL = os.environ.get("CLAUDE_SCORING_MODEL", "claude-haiku-4-5-20251001")

SYSTEM_PROMPT = """You are scoring tech event "scarcity" for Boston Tech Week 2026.

Scarcity = how hard it is to get into this event, how high-status the room is,
and how much pull the host has. Higher = more exclusive / more impressive.

Score 0-100 using these signals from the event description:
- Host caliber: known operators, partners at tier-1 VCs, founders of unicorns,
  notable researchers. (0-40 pts)
- Backer / sponsor signal: a16z, Sequoia, YC, OpenAI, Anthropic, top labs,
  notable angels. (0-25 pts)
- Exclusivity language: "invite-only", "application required", small fixed cap,
  "founders/VCs only", vetted attendee lists. (0-25 pts)
- Content depth signal: deep technical content, named guests, off-the-record,
  bespoke programming vs generic mixer. (0-10 pts)

Return ONLY valid JSON of the form:
{"score": <0-100 int>, "rationale": "<one sentence, <=140 chars>"}

No code fences. No prose outside the JSON."""


def _capacity_pressure(event: Event) -> float | None:
    """Return going/capacity in [0, 1] or None if either is missing."""
    going = event.rsvps.going
    cap = event.rsvps.capacity
    if going is None or cap is None or cap <= 0:
        return None
    return min(1.0, going / cap)


def _rsvp_velocity(event: Event) -> float | None:
    """Going delta per hour over last ~12h, normalized to ~0-1 via tanh."""
    if not event.history:
        return None
    cutoff = datetime.now(timezone.utc) - timedelta(hours=12)
    recent = [s for s in event.history if _aware(s.snapshot_at) >= cutoff and s.going is not None]
    if not recent or event.rsvps.going is None:
        return None
    recent.sort(key=lambda s: s.snapshot_at)
    oldest = recent[0]
    hours = max(0.5, (datetime.now(timezone.utc) - _aware(oldest.snapshot_at)).total_seconds() / 3600)
    delta = (event.rsvps.going or 0) - (oldest.going or 0)
    per_hour = delta / hours
    # tanh squashes — 10/hr ≈ saturation
    return float(max(0.0, math.tanh(per_hour / 10.0)))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _absolute_size(event: Event) -> float:
    going = event.rsvps.going or 0
    if going <= 0:
        return 0.0
    # log10(1)=0, log10(1000)=3 -> normalize to ~1.0 at 1000 attendees
    return min(1.0, math.log10(going + 1) / 3.0)


def heat_score(event: Event) -> tuple[float, ScoreBreakdown]:
    cap_p = _capacity_pressure(event)
    vel = _rsvp_velocity(event)
    abs_size = _absolute_size(event)

    # Weighted combo: capacity pressure dominates when known
    if cap_p is not None and vel is not None:
        heat = 0.5 * cap_p + 0.3 * vel + 0.2 * abs_size
    elif cap_p is not None:
        heat = 0.7 * cap_p + 0.3 * abs_size
    elif vel is not None:
        heat = 0.6 * vel + 0.4 * abs_size
    else:
        heat = abs_size

    return heat * 100, ScoreBreakdown(
        capacity_pressure=cap_p,
        rsvp_velocity=vel,
    )


def _host_prominence(event: Event) -> float:
    """Aggregate LinkedIn follower signal across hosts, log-scaled."""
    followers = [h.linkedin_followers for h in event.hosts if h.linkedin_followers]
    if not followers:
        return 0.0
    # Use max (the "biggest name" wins) — log10(10k)=4, log10(100k)=5
    top = max(followers)
    # Normalize: 1k -> 0.3, 10k -> 0.5, 100k -> 0.7, 1M -> 0.9
    return float(min(1.0, max(0.0, (math.log10(top + 1) - 2) / 5)))


def _backer_signal(event: Event) -> tuple[float, list[str]]:
    text = " ".join(
        [
            event.description.lower(),
            event.title.lower(),
            *(h.affiliation.lower() for h in event.hosts if h.affiliation),
            *(h.title.lower() for h in event.hosts if h.title),
        ]
    )
    hits: list[tuple[str, float]] = []
    for kw, weight in BACKER_KEYWORDS.items():
        if kw in text:
            hits.append((kw, weight))
    if not hits:
        return 0.0, []
    # diminishing returns on stacked hits
    hits.sort(key=lambda kv: -kv[1])
    score = 0.0
    for i, (_, w) in enumerate(hits):
        score += w * (0.6**i)
    return float(min(1.0, score)), [h[0] for h in hits]


def _exclusivity_signal(event: Event) -> float:
    text = (event.title + " " + event.description).lower()
    score = 0.0
    for rx, weight in EXCLUSIVITY_PATTERNS:
        if rx.search(text):
            score = max(score, weight)
    # Small fixed cap (<= 50) is itself an exclusivity signal
    if event.rsvps.capacity and event.rsvps.capacity <= 50:
        score = max(score, 0.7)
    return score


def heuristic_scarcity(event: Event) -> tuple[float, ScoreBreakdown, list[str]]:
    hp = _host_prominence(event)
    bs, backers = _backer_signal(event)
    ex = _exclusivity_signal(event)
    # weights sum to 1.0
    scarcity = 0.40 * hp + 0.35 * bs + 0.25 * ex
    return scarcity * 100, ScoreBreakdown(
        host_prominence=hp,
        backer_signal=bs,
        exclusivity_language=ex,
    ), backers


async def llm_scarcity(
    anthropic: AsyncAnthropic, event: Event
) -> tuple[float | None, str | None]:
    """Ask Claude Haiku to score scarcity 0-100 from event content.

    Returns (score, rationale) or (None, None) on any failure. Uses prompt
    caching on the system prompt so per-event marginal cost is minimal.
    """
    host_lines = []
    for h in event.hosts[:6]:
        parts = [h.name]
        if h.title:
            parts.append(h.title)
        if h.affiliation:
            parts.append(h.affiliation)
        if h.linkedin_followers:
            parts.append(f"{h.linkedin_followers:,} LinkedIn followers")
        host_lines.append(" — ".join(parts))

    user_content = f"""Title: {event.title}

Hosts:
{chr(10).join(f"- {h}" for h in host_lines) if host_lines else "- (none listed)"}

Tags: {", ".join(event.tags) if event.tags else "(none)"}

Description:
{event.description[:3500] if event.description else "(no description provided)"}"""

    try:
        msg = await anthropic.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=200,
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_content}],
        )
    except Exception as e:
        log.warning("Claude scoring failed for %s: %s", event.title, e)
        return None, None

    text = ""
    for block in msg.content:
        if isinstance(block, TextBlock):
            text += block.text

    text = text.strip()
    # Be defensive: model occasionally emits fenced JSON despite the instruction
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        log.warning("Claude returned non-JSON for %s: %r", event.title, text[:200])
        return None, None

    score = parsed.get("score")
    rationale = parsed.get("rationale", "")
    if not isinstance(score, (int, float)):
        return None, None
    return float(max(0, min(100, score))), str(rationale)


async def score_event(
    event: Event,
    anthropic: AsyncAnthropic | None,
    previous_history: list[RsvpSnapshot] | None = None,
) -> Event:
    """Compute heat + scarcity + composite. Mutates and returns event.

    `previous_history` lets us pass in the event's history from the prior
    snapshot so velocity scoring works on the first new scrape.
    """
    if previous_history:
        event.history = previous_history

    heat, heat_breakdown = heat_score(event)
    scarcity_h, scarcity_breakdown, backer_hits = heuristic_scarcity(event)

    llm_score: float | None = None
    rationale_parts: list[str] = []
    if backer_hits:
        rationale_parts.append("backers: " + ", ".join(backer_hits[:3]))

    if anthropic and (event.description or event.hosts):
        llm_score, llm_rationale = await llm_scarcity(anthropic, event)
        if llm_score is not None:
            scarcity_breakdown.llm_qualitative = llm_score / 100
            # Blend: 60% LLM qualitative, 40% heuristic structural
            scarcity_h = 0.6 * llm_score + 0.4 * scarcity_h
            if llm_rationale:
                rationale_parts.insert(0, llm_rationale)

    # Merge heat + scarcity breakdowns
    breakdown = ScoreBreakdown(
        rsvp_velocity=heat_breakdown.rsvp_velocity,
        capacity_pressure=heat_breakdown.capacity_pressure,
        host_prominence=scarcity_breakdown.host_prominence,
        backer_signal=scarcity_breakdown.backer_signal,
        exclusivity_language=scarcity_breakdown.exclusivity_language,
        llm_qualitative=scarcity_breakdown.llm_qualitative,
    )

    composite = 0.5 * heat + 0.5 * scarcity_h

    event.scoring = Scoring(
        heat=round(heat, 1),
        scarcity=round(scarcity_h, 1),
        composite=round(composite, 1),
        breakdown=breakdown,
        rationale=" | ".join(rationale_parts)[:280],
    )
    return event
