"""What Yoisho offers, by pillar (TARGETING section 2).

An opportunity always names one of these, or there is no opportunity.
"""

OFFERS = {
    # LEARN: Japanese language education
    "LEARN_JLPT": ("LEARN", "JLPT N5 to N1 preparation and structured courses"),
    "LEARN_BEGINNER": ("LEARN", "Beginner programs"),
    "LEARN_SPOKEN": ("LEARN", "Spoken Japanese and practical communication"),
    "LEARN_BUSINESS": ("LEARN", "Business Japanese and Japanese for the workplace"),
    "LEARN_CORPORATE": ("LEARN", "Customized corporate training for employees"),
    "LEARN_INSTITUTION": ("LEARN", "Japanese training for institutions and organizations"),
    "LEARN_PRODUCTS": ("LEARN", "Learning products and digital learning resources"),
    # STUDY: Study in Japan
    "STUDY_COUNSELLING": ("STUDY", "Study in Japan counselling"),
    "STUDY_ADMISSIONS": ("STUDY", "Language school, university and higher education admissions"),
    "STUDY_RECRUITMENT": ("STUDY", "Student recruitment and admissions assistance"),
    "STUDY_PARTNERSHIP": ("STUDY", "School and university partnership in Japan"),
    "STUDY_PATHWAY": ("STUDY", "Pathway planning and education partnership development"),
    "STUDY_SOURCING": ("STUDY", "India-based student sourcing and recruitment partnership"),
    # WORK: India to Japan recruitment and workforce
    "WORK_SOURCING": ("WORK", "Indian talent sourcing for Japanese employers"),
    "WORK_SSW": ("WORK", "SSW recruitment"),
    "WORK_ENGINEERS": ("WORK", "Engineers and technical professionals"),
    "WORK_SKILLED": ("WORK", "Skilled and semi-skilled workforce"),
    "WORK_PARTNERSHIP": ("WORK", "Recruitment partnership in India and Japan"),
    "WORK_SHORTAGE": ("WORK", "Workforce sourcing for industries with labour shortages"),
    "WORK_PREPARATION": ("WORK", "Candidate preparation: Japanese training and readiness"),
    # Strategic
    "STRATEGIC": ("OTHER", "Strategic India to Japan partnership"),
}

RELATIONSHIP_ROLES = {
    "CLIENT": "Client",
    "PARTNER": "Partner",
    "RECRUITMENT_SOURCE": "Recruitment source",
    "STUDENT_SOURCE": "Student source (an organization sending students)",
    "STRATEGIC": "Strategic relationship",
}

# Kinds of Japan connection evidence (brief section 8.4), by strength.
JAPAN_LINKS = {
    # direct: the organization is Japanese, or part of a Japanese group
    "PARENT": "Japanese parent company",
    "SUBSIDIARY": "Japanese subsidiary",
    "OWNERSHIP": "Japanese ownership",
    "LOCATED_IN_JAPAN": "Based in Japan",
    # strong: real business with Japan
    "OPERATIONS": "Japanese operations",
    "INVESTORS": "Japanese investors",
    "PARTNERS": "Japanese partners",
    "PROJECTS": "India-Japan projects",
    "CONTRACTS": "India-Japan contracts",
    "EXPANSION": "Japanese expansion",
    # supporting: a link, not yet a relationship
    "CLIENTS": "Japanese clients",
    "SUPPLIERS": "Japanese suppliers",
    "HIRING": "Japanese hiring",
    "LANGUAGE": "Japanese language requirements",
    "PRODUCTS": "Japan-related products",
    "ACTIVITY": "Other Japan-related business activity",
}
DIRECT_LINKS = {"PARENT", "SUBSIDIARY", "OWNERSHIP", "LOCATED_IN_JAPAN"}
STRONG_LINKS = {"OPERATIONS", "INVESTORS", "PARTNERS", "PROJECTS", "CONTRACTS", "EXPANSION"}

LEVELS3 = ("LOW", "MEDIUM", "HIGH")


def catalog_text() -> str:
    lines = []
    for key, (pillar, label) in OFFERS.items():
        lines.append(f"{key} ({pillar}): {label}")
    return "\n".join(lines)
