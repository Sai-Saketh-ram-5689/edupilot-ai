"""Registry of host-side skills (see base.py for the design)."""

from __future__ import annotations

from backend.agents.skills.assessment import GENERATE as GENERATE_PAPER
from backend.agents.skills.assessment import REPLACE as REPLACE_QUESTION
from backend.agents.skills.base import Skill
from backend.agents.skills.evaluation import SKILL as EVALUATE
from backend.agents.skills.learning import SKILL as WORKSHEETS

SKILLS: dict[str, Skill] = {s.name: s for s in (WORKSHEETS, GENERATE_PAPER, REPLACE_QUESTION, EVALUATE)}
