"""Rule-based role-type tagging (German + English), so you can filter thesis / internship / trainee roles.

A posting can carry several tags (e.g. "Praktikum mit anschließender Masterarbeit" -> internship + thesis);
they are stored comma-separated in Job.job_type, most specific first.
"""
from __future__ import annotations

import re

# Ordered by precedence: the first matching tag is the "primary" type.
JOB_TYPES = ["thesis", "phd", "working_student", "internship", "graduate_trainee", "entry_level", "other"]

LABELS = {
    "thesis": "Thesis (Bachelor/Master)",
    "phd": "PhD / Doktorand",
    "working_student": "Working student (Werkstudent)",
    "internship": "Internship (Praktikum)",
    "graduate_trainee": "Graduate / trainee program",
    "entry_level": "Entry level / junior",
    "other": "Other",
}

_TITLE_RULES: dict[str, list[str]] = {
    "thesis": [
        r"[a-z]*abschlussarbeit(en)?", r"master-?arbeit", r"bachelor-?arbeit", r"diplomarbeit", r"studienarbeit",
        r"thesis", r"(bachelor|master|abschluss)-?thesis", r"master-?and(in)?", r"bachelor-?and(in)?", r"diplomand(in)?",
        r"master'?s? thesis", r"bachelor'?s? thesis", r"final thesis",
    ],
    # Not bare "Promotion": in German it means PhD, but it's also marketing ("Promotion Marketing").
    "phd": [r"ph\.? ?d", r"doktorand(in|innen|en)?", r"promotionsstelle", r"promotionsvorhaben", r"doctoral",
            r"doctorate"],
    "working_student": [
        r"[a-z]*werkstudent(in|innen|en)?", r"werkstudierende[rn]?", r"working student", r"studentische[rn]? (hilfskraft|mitarbeiter)",
        r"student assistant", r"hiwi", r"student job",
    ],
    "internship": [
        r"[a-z]*praktikum", r"[a-z]*praktikant(in|en)?", r"praxissemester", r"intern", r"interns",
        r"internship", r"co-?op", r"summer student", r"praktika",
    ],
    "graduate_trainee": [
        r"[a-z]*trainee(s)?", r"traineeprogramm", r"trainee-?programm?e?", r"graduate (program|programme|scheme|trainee)",
        r"graduate", r"absolvent(in|en)?", r"hochschulabsolvent(in|en)?", r"berufseinsteiger(in)?",
        r"young professional", r"rotation(al)? program(me)?", r"early careers?", r"new grad",
        r"(management|leadership|talent|career) development program(me)?", r"direkteinstiegsprogramm",
    ],
    "entry_level": [r"junior", r"entry[- ]level", r"berufseinstieg", r"einsteiger(in)?", r"associate"],
}

# Structured hints some ATSs give (SmartRecruiters, Personio, Lever, Ashby, Arbeitsagentur).
_HINT_MAP = {
    "intern": "internship", "internship": "internship", "praktikum_trainee": "internship",
    "working_student": "working_student", "werkstudent": "working_student",
    "trainee": "graduate_trainee", "graduate": "graduate_trainee",
    "entry_level": "entry_level", "entry-level": "entry_level", "student": "internship",
}

_COMPILED = {
    t: re.compile(r"(?<![a-z])(" + "|".join(pats) + r")(?![a-z])", re.IGNORECASE)
    for t, pats in _TITLE_RULES.items()
}


def _normalize(text: str) -> str:
    return (text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
                .replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue"))


def classify(title: str, hints: list[str] | None = None) -> list[str]:
    """Return role-type tags for a posting, most specific first (never empty)."""
    t = _normalize(title or "")
    tags = [jt for jt, rx in _COMPILED.items() if rx.search(t) or rx.search(title or "")]
    # "Graduate" in a thesis/internship title is about the candidate, not a grad program.
    if "graduate_trainee" in tags and any(x in tags for x in ("thesis", "internship", "working_student")):
        tags.remove("graduate_trainee")
    if not tags:
        for h in hints or []:
            mapped = _HINT_MAP.get(h.strip().lower().replace(" ", "_"))
            if mapped and mapped not in tags:
                tags.append(mapped)
    # entry_level is only a fallback when nothing more specific matched
    if len(tags) > 1 and "entry_level" in tags:
        tags.remove("entry_level")
    tags.sort(key=JOB_TYPES.index)
    return tags or ["other"]


def has_any_type(job_type: str | None, wanted: list[str]) -> bool:
    if not wanted:
        return True
    tags = set((job_type or "other").split(","))
    return bool(tags & set(wanted))
