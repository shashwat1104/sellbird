"""Discovery presets: the founder's 15 searches, in priority order.

Each preset builds real web-search phrases. Territories rank results, they
never wall them off (TARGETING section 5): a preset searches its priority
cities first, then broad phrases with no city. Priority groups follow
TARGETING section 6: 1 Japanese companies in India, 2 schools and
universities in Japan, 3 employers and the recruitment ecosystem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

INDIA_TIERS: list[list[str]] = [
    ["Delhi NCR", "Gurugram", "Noida"],
    ["Mumbai", "Pune"],
    ["Bengaluru"],
    ["Chennai"],
    ["Hyderabad"],
    ["Ahmedabad"],
]
JAPAN_TIERS: list[list[str]] = [["Tokyo"], ["Osaka"], ["Nagoya"], ["Fukuoka"], ["Kyoto"]]


# Territory breaks near-ties (TARGETING section 5): points added when ranking.
TIER_BONUS = {1: 5, 2: 4, 3: 3, 4: 2, 5: 1}

CITY_ALIASES = {"delhi": "delhi ncr", "new delhi": "delhi ncr", "ncr": "delhi ncr", "gurgaon": "gurugram",
                "greater noida": "noida", "bombay": "mumbai", "navi mumbai": "mumbai", "bangalore": "bengaluru",
                "madras": "chennai", "secunderabad": "hyderabad", "tokyo-to": "tokyo", "osaka-shi": "osaka"}


def tier_of(city: str) -> int | None:
    """1-based tier of a priority city, India or Japan; None elsewhere."""
    c = (city or "").strip().lower()
    c = CITY_ALIASES.get(c, c)
    for tiers in (INDIA_TIERS, JAPAN_TIERS):
        for n, group in enumerate(tiers, start=1):
            if any(c == g.lower() for g in group):
                return n
    return None


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    group: int                      # 1, 2, 3, or 0 for any
    pillar: str                     # LEARN, STUDY, WORK, MULTI, OTHER
    territory: str                  # india, japan
    org_type: str                   # default type for saved results
    city_phrases: tuple[str, ...]   # use {city}
    broad_phrases: tuple[str, ...] = field(default_factory=tuple)
    country: str = ""

    def cities(self) -> list[str]:
        tiers = INDIA_TIERS if self.territory == "india" else JAPAN_TIERS
        return [c for group in tiers for c in group]

    def phrases(self, cities: list[str] | None = None, keywords: str = "",
                limit: int = 6) -> list[str]:
        """Search phrases in priority order: chosen (or default) cities first,
        tier by tier, then broad phrases. Keywords are added to each phrase."""
        chosen = [c for c in (cities or self.cities()) if c.strip()]
        out: list[str] = []
        for city in chosen:
            for template in self.city_phrases:
                out.append(template.format(city=city))
        out += list(self.broad_phrases)
        extra = " ".join((keywords or "").split())
        if extra:
            out = [f"{p} {extra}" for p in out]
        seen, unique = set(), []
        for p in out:
            if p.lower() not in seen:
                seen.add(p.lower())
                unique.append(p)
        return unique[:max(1, int(limit))]


PRESETS: dict[str, Preset] = {p.key: p for p in [
    # Priority 1: Japanese companies operating in India
    Preset("jp_companies_india", "Japanese companies in India", 1, "MULTI", "india",
           "Japanese company in India",
           ("Japanese company office {city} India", "Japanese subsidiary {city} India careers"),
           ("list of Japanese companies in India", "Japanese company expanding operations in India"),
           country="India"),
    Preset("india_japan_manufacturing", "India–Japan manufacturing", 1, "MULTI", "india",
           "Manufacturer",
           ("Japanese manufacturing plant {city} India", "India Japan joint venture manufacturer {city}"),
           ("Japanese manufacturer new plant India",), country="India"),
    Preset("jp_automotive", "Japanese automotive companies", 1, "MULTI", "india", "Automotive",
           ("Japanese automotive supplier {city} India", "Japanese auto parts company {city}"),
           ("Japanese automotive component makers in India",), country="India"),
    Preset("strategic_companies", "Strategic companies", 1, "MULTI", "india",
           "Indian company with Japan links",
           ("Indian company Japan clients {city}", "India Japan business operations {city} company"),
           ("Indian company opens office in Japan", "Japan investment India company announcement"),
           country="India"),
    # Priority 2: schools, universities and institutions in Japan
    Preset("jp_language_schools", "Japanese language schools", 2, "STUDY", "japan",
           "Japanese language school (Japan)",
           ("Japanese language school {city} international students",),
           ("Japanese language school accepting Indian students",), country="Japan"),
    Preset("jp_universities", "Japanese universities", 2, "STUDY", "japan", "University",
           ("university {city} international admissions undergraduate English",),
           ("Japanese university recruiting Indian students", "Japan university India office partnership"),
           country="Japan"),
    Preset("study_in_japan_partners", "Study in Japan partners", 2, "STUDY", "japan",
           "Vocational school (Japan)",
           ("vocational school senmon gakko {city} international students",),
           ("Japanese college international student recruitment agents India",), country="Japan"),
    Preset("student_recruitment_partners", "Student recruitment partners", 2, "STUDY", "india",
           "Study abroad consultancy",
           ("study abroad consultancy {city}", "overseas education consultants {city} Germany Canada"),
           ("study abroad consultants Punjab", "study abroad consultants Chandigarh"),
           country="India"),
    # Priority 3: employers and the recruitment ecosystem
    Preset("jp_recruitment_employers", "Japan recruitment employers", 3, "WORK", "japan", "Employer",
           ("{city} company hiring foreign engineers English", "{city} company hiring Indian engineers"),
           ("Japanese company hiring engineers from India",), country="Japan"),
    Preset("ssw_employers", "SSW employers", 3, "WORK", "japan", "Employer",
           ("specified skilled worker employer {city} foreign workers",),
           ("Japan specified skilled worker India recruitment", "特定技能 インド人 採用 企業"),
           country="Japan"),
    Preset("india_recruitment_partners", "India recruitment partners", 3, "WORK", "india",
           "Recruitment agency",
           ("overseas recruitment agency {city} Japan placement",),
           ("Indian recruitment agency Japan jobs", "sending organization India Japan workers"),
           country="India"),
    Preset("jp_business_partnerships", "Japanese business partnerships", 0, "OTHER", "india",
           "Industry association",
           ("India Japan business council {city}", "Japan chamber of commerce {city} India"),
           ("India Japan business partnership association",), country="India"),
    Preset("jp_hospitality", "Japanese hospitality companies", 3, "WORK", "japan", "Employer",
           ("{city} hotel hiring foreign staff",),
           ("Japan hotel group recruiting overseas staff",), country="Japan"),
    Preset("jp_healthcare_caregiving", "Japanese healthcare and caregiving", 3, "WORK", "japan",
           "Employer",
           ("{city} caregiving facility foreign workers", "{city} nursing care company foreign staff"),
           ("Japan caregiving companies hiring Indian workers",), country="Japan"),
    Preset("jp_construction_manufacturing", "Japanese construction and manufacturing", 3, "WORK",
           "japan", "Employer",
           ("{city} construction company foreign workers", "{city} manufacturer hiring foreign workers"),
           ("Japan construction labour shortage foreign workers companies",), country="Japan"),
]}


def ordered() -> list[Preset]:
    """Presets in the founder's priority order: group 1, 2, 3, then any."""
    return sorted(PRESETS.values(), key=lambda p: (p.group or 9, list(PRESETS).index(p.key)))
