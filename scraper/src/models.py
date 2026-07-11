"""Pydantic models for scraped event data.

The shape here is the contract with the web/ frontend — it is serialized to
data/events.json and consumed by web/lib/data.ts. Keep field names stable.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Platform = Literal["partiful", "luma", "eventbrite", "tech-week", "other"]


class Host(BaseModel):
    name: str
    affiliation: str | None = None
    title: str | None = None
    linkedin_url: str | None = None
    linkedin_followers: int | None = None
    twitter_url: str | None = None


class Venue(BaseModel):
    name: str | None = None
    address: str | None = None
    neighborhood: str | None = None


class Rsvps(BaseModel):
    going: int | None = None
    interested: int | None = None
    waitlist: int | None = None
    capacity: int | None = None


class ScoreBreakdown(BaseModel):
    rsvp_velocity: float | None = None
    capacity_pressure: float | None = None
    host_prominence: float = 0.0
    backer_signal: float = 0.0
    exclusivity_language: float = 0.0
    llm_qualitative: float | None = None


class Scoring(BaseModel):
    heat: float = Field(0.0, ge=0, le=100)
    scarcity: float = Field(0.0, ge=0, le=100)
    composite: float = Field(0.0, ge=0, le=100)
    breakdown: ScoreBreakdown = Field(default_factory=ScoreBreakdown)
    rationale: str = ""


class RsvpSnapshot(BaseModel):
    snapshot_at: datetime
    going: int | None = None
    interested: int | None = None
    waitlist: int | None = None


class Event(BaseModel):
    id: str
    title: str
    description: str = ""
    url: str
    platform: Platform = "other"
    tech_week_url: str | None = None

    start: datetime | None = None
    end: datetime | None = None
    timezone: str = "America/New_York"

    venue: Venue = Field(default_factory=Venue)
    hosts: list[Host] = Field(default_factory=list)

    tags: list[str] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)

    rsvps: Rsvps = Field(default_factory=Rsvps)
    scoring: Scoring = Field(default_factory=Scoring)
    history: list[RsvpSnapshot] = Field(default_factory=list)

    fetched_at: datetime


class RadarSnapshot(BaseModel):
    """Top-level shape of data/events.json."""

    generated_at: datetime
    source: str = "https://www.tech-week.com/calendar/boston"
    event_count: int
    events: list[Event]
    all_tags: list[str] = Field(default_factory=list)
    all_filters: list[str] = Field(default_factory=list)
    all_neighborhoods: list[str] = Field(default_factory=list)
