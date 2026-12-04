from collections import Counter
from datetime import datetime, timezone
import re
from bs4 import BeautifulSoup

# Approximate FX rates to USD for cross-market salary comparisons in Power BI
FX_TO_USD = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "CAD": 0.72,
    "AUD": 0.65,
}

# Your MVP Skill Dictionary split into Hard Tools vs. Business/Domain Skills.
# Regex word boundaries (\b) prevent false matches (e.g., "AI" inside "email").
SKILL_PATTERNS: dict[str, tuple[str, str]] = {
    # Hard Tools & Tech
    "SQL": ("Hard Tool", r"\bsql\b|\bpostgresql\b|\bmysql\b|\bsnowflake\b|\bbigquery\b"),
    "Power BI": ("Hard Tool", r"\bpower\s*bi\b"),
    "Python": ("Hard Tool", r"\bpython\b"),
    "Excel": ("Hard Tool", r"\bexcel\b|\bspreadsheets?\b|\bgoogle\s+sheets\b"),
    "Power Automate": ("Hard Tool", r"\bpower\s*automate\b"),
    "DAX": ("Hard Tool", r"\bdax\b"),
    "Tableau": ("Hard Tool", r"\btableau\b"),
    "Looker": ("Hard Tool", r"\blooker\b"),
    "dbt": ("Hard Tool", r"\bdbt\b"),
    "AI / AI Agents": (
        "Hard Tool",
        r"\bai\s*agents?\b|\bagentic\s+ai\b|\bartificial\s+intelligence\b|\bllms?\b|\bgenerative\s+ai\b",
    ),
    # Business & Domain Skills
    "Business Intelligence": ("Domain Skill", r"\bbusiness\s+intelligence\b|\bbi\s+(?:tools?|solutions?|reporting|dashboards?)\b"),
    "Data Analysis": ("Domain Skill", r"\bdata\s+analy(?:sis|tics)\b"),
    "Data Visualization": ("Domain Skill", r"\bdata\s+visualization\b|\bdata\s+viz\b"),
    "Dashboards & Reporting": ("Domain Skill", r"\bdashboards?\b|\breporting\b"),
    "Process Automation": ("Domain Skill", r"\b(?:process|workflow)\s+automation\b|\bautomating\s+(?:workflows?|processes?)\b"),
    "KPIs & Metrics": ("Domain Skill", r"\bkpis?\b|\bkey\s+performance\s+indicators?\b|\bperformance\s+metrics?\b"),
    "Data Science": ("Domain Skill", r"\bdata\s+science\b|\bmachine\s+learning\b"),
    "Process Optimization": ("Domain Skill", r"\bprocess\s+(?:mapping|optimization|improvement)\b"),
    "Business Analysis": ("Domain Skill", r"\bbusiness\s+analysis\b|\brequirements?\s+gathering\b"),
    "Stakeholder Management": ("Domain Skill", r"\bstakeholders?\b"),
    "Financial Analysis & Budgeting": ("Domain Skill", r"\bfinancial\s+(?:analysis|modeling)\b|\bbudgeting\b|\bfp&a\b"),
    "Risk, Control & GRC": ("Domain Skill", r"\bgrc\b|\brisk\s+(?:and|&)\s+control\b|\binternal\s+audit\b|\bcompliance\b"),
    "Data-Driven Decisions": ("Domain Skill", r"\bdata-driven\b|\bactionable\s+insights?\b"),
}

WORK_AUTH_KNOCKOUT_PATTERNS = (
    r"us\s+work\s+authorization",
    r"authorized\s+to\s+work\s+in\s+the\s+(?:us|u\.s\.|united\s+states|uk|eu)",
    r"without\s+(?:the\s+need\s+for\s+)?(?:visa\s+)?sponsorship",
    r"no\s+(?:visa\s+)?sponsorship",
    r"must\s+(?:be\s+)?(?:located|reside|based)\s+in\s+(?:the\s+)?(?:us|u\.s\.|united\s+states|uk|eu|europe)",
    r"us\s+citizens?\s+only",
    r"eu\s+residents?\s+only",
    r"right\s+to\s+work\s+in\s+the\s+(?:uk|eu|us)",
)

WORLDWIDE_FRIENDLY_PATTERNS = (
    r"\bworldwide\b",
    r"\bwork\s+from\s+anywhere\b",
    r"\bglobal(?:ly)?\s+remote\b",
    r"\blatam\b|\blatin\s+america\b|\bbrazil\b",
)


def clean_html(raw_html: str) -> str:
    """Strip HTML tags and collapse extra whitespace into clean plain text."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(separator=" ")
    return re.sub(r"\s+", " ", text).strip()


def categorize_role(title: str) -> str:
    """Map raw job titles into clean BI dashboard role buckets."""
    t = title.lower()
    if "analytics engineer" in t:
        return "Analytics Engineer"
    if "business intelligence" in t or "bi " in t or " bi" in t:
        return "Business Intelligence"
    if "business analyst" in t:
        return "Business Analyst"
    if "data analyst" in t:
        return "Data Analyst"
    return "Other BI/Data"


def extract_min_years_experience(text: str) -> int | None:
    """Extract minimum years of experience mentioned in the job description."""
    patterns = [
        r"(\d{1,2})\s*(?:\+|plus|\s*-\s*\d{1,2}|\s+to\s+\d{1,2})?\s*years?(?:\s+of)?\s+(?:relevant\s+|professional\s+|hands-on\s+|work\s+|proven\s+|direct\s+)?experience",
        r"at\s+least\s+(\d{1,2})\s*years?",
        r"minimum\s+(?:of\s+)?(\d{1,2})\s*years?",
    ]
    matches: list[int] = []
    lower_text = text.lower()
    for pattern in patterns:
        for found in re.findall(pattern, lower_text):
            years = int(found)
            if 1 <= years <= 15:  # Ignore bogus numbers like "100 years in business"
                matches.append(years)
    return min(matches) if matches else None


def classify_clean_seniority(title: str, raw_level: str, min_years: int | None) -> str:
    """Infer reliable seniority from title, years of experience, and clean API tags."""
    t = f" {title.lower()} "
    lvl = raw_level.lower()

    if any(k in t for k in (" intern", "trainee", "apprentice")):
        return "Intern / Trainee"
    if any(k in t for k in ("junior", " jr.", " jr ", "entry", "associate", "analyst i ")):
        return "Junior / Entry"
    if any(k in t for k in ("director", "vp ", "head of", "chief")):
        return "Director / Exec"
    if any(k in t for k in ("lead", "manager", "principal", "staff", "architect")):
        return "Lead / Principal"
    if any(k in t for k in ("senior", " sr.", " sr ", "iii")):
        return "Senior"

    # Fall back to years-of-experience thresholds if title has no explicit level
    if min_years is not None:
        if min_years <= 2:
            return "Junior / Entry"
        if min_years <= 4:
            return "Mid-level"
        return "Senior"

    # Last fallback: trust only non-inflated API tags
    if "entry" in lvl or "junior" in lvl:
        return "Junior / Entry"
    if "mid" in lvl:
        return "Mid-level"
    if "senior" in lvl:
        return "Senior"
    return "Mid-level / Unspecified"


def detect_work_auth_status(raw_location: str, description_text: str) -> str:
    """Detect geographic or visa knockout requirements vs. global/LATAM-friendly roles."""
    text = description_text.lower()
    loc = raw_location.lower()

    if any(re.search(p, text) for p in WORK_AUTH_KNOCKOUT_PATTERNS):
        return "Strict Work Auth / Local Only"
    if "worldwide" in loc or any(re.search(p, text) for p in WORLDWIDE_FRIENDLY_PATTERNS):
        return "Worldwide / LATAM-Friendly"
    return "Region-Restricted (Check Listing)"


def detect_degree_requirement(description_text: str) -> str:
    """Identify whether the listing mentions a Bachelor's or Master's degree."""
    text = description_text.lower()
    if re.search(r"\bmaster'?s?\b|\bmba\b|\bphd\b|\bgraduate\s+degree\b", text):
        return "Master's / Advanced Mentioned"
    if re.search(r"\bbachelor'?s?\b|\bbs\s*/\s*ba\b|\bundergraduate\s+degree\b|\bcollege\s+degree\b", text):
        return "Bachelor's Mentioned"
    return "Not Specified"


def extract_skills(title: str, description_text: str) -> list[tuple[str, str]]:
    """Return all matched (skill_name, skill_category) pairs from title + description."""
    combined_text = f"{title} {description_text}".lower()
    matched: list[tuple[str, str]] = []
    for skill_name, (category, pattern) in SKILL_PATTERNS.items():
        if re.search(pattern, combined_text):
            matched.append((skill_name, category))
    return matched


def normalize_annual_usd(
    salary_min: float | int | None,
    salary_max: float | int | None,
    currency: str,
    period: str,
) -> float | None:
    """Convert structured salary bounds into an estimated annual USD midpoint."""
    if salary_min is None and salary_max is None:
        return None

    low = float(salary_min) if salary_min is not None else float(salary_max)
    high = float(salary_max) if salary_max is not None else float(salary_min)
    midpoint = (low + high) / 2.0

    # Normalize pay period to annual
    p = (period or "yearly").lower()
    if "hour" in p:
        midpoint *= 2080
    elif "month" in p:
        midpoint *= 12

    rate = FX_TO_USD.get((currency or "USD").upper(), 1.0)
    return round(midpoint * rate, 2)


def transform_jobs(raw_jobs: list[dict]) -> tuple[list[dict], list[dict]]:
    """Transform raw extracted jobs into clean `jobs` and `job_skills` tables."""
    scraped_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    clean_jobs: list[dict] = []
    job_skills: list[dict] = []

    for job in raw_jobs:
        title = job.get("title", "")
        description_text = clean_html(job.get("description_html", ""))
        min_years = extract_min_years_experience(description_text)
        clean_seniority = classify_clean_seniority(
            title=title,
            raw_level=job.get("raw_level", ""),
            min_years=min_years,
        )
        matched_skills = extract_skills(title, description_text)
        salary_mid_usd = normalize_annual_usd(
            job.get("salary_min"),
            job.get("salary_max"),
            job.get("salary_currency", ""),
            job.get("salary_period", ""),
        )

        clean_jobs.append(
            {
                "source_job_id": job["source_job_id"],
                "source_api": job["source_api"],
                "title": title,
                "role_category": categorize_role(title),
                "company": job.get("company", ""),
                "market": job.get("market", ""),
                "raw_location": job.get("raw_location", ""),
                "clean_seniority": clean_seniority,
                "is_junior_friendly": clean_seniority in ("Intern / Trainee", "Junior / Entry"),
                "employment_type": job.get("employment_type", ""),
                "min_years_experience": min_years,
                "work_auth_status": detect_work_auth_status(
                    job.get("raw_location", ""), description_text
                ),
                "degree_requirement": detect_degree_requirement(description_text),
                "salary_min": job.get("salary_min"),
                "salary_max": job.get("salary_max"),
                "salary_currency": job.get("salary_currency", ""),
                "salary_period": job.get("salary_period", ""),
                "salary_mid_usd_est": salary_mid_usd,
                "skills_count": len(matched_skills),
                "published_at": job.get("published_at", ""),
                "scraped_date": scraped_date,
                "url": job.get("url", ""),
                "description_text": description_text,
            }
        )

        for skill_name, skill_category in matched_skills:
            job_skills.append(
                {
                    "source_job_id": job["source_job_id"],
                    "skill": skill_name,
                    "skill_category": skill_category,
                }
            )

    return clean_jobs, job_skills


if __name__ == "__main__":
    from extract import extract_all_jobs

    print("Running Extract -> Transform pipeline test...\n")
    raw_listings = extract_all_jobs()
    jobs_table, skills_table = transform_jobs(raw_listings)

    seniority_counts = Counter(j["clean_seniority"] for j in jobs_table)
    role_counts = Counter(j["role_category"] for j in jobs_table)
    auth_counts = Counter(j["work_auth_status"] for j in jobs_table)
    top_skills = Counter(s["skill"] for s in skills_table).most_common(12)

    print("\n" + "=" * 60)
    print(f"Transformed Jobs: {len(jobs_table)} | Total Skill Matches: {len(skills_table)}")
    print(f"Role Categories:  {dict(role_counts)}")
    print(f"Clean Seniority:  {dict(seniority_counts)}")
    print(f"Work Auth Status: {dict(auth_counts)}")
    print("Top Skills Detected:")
    for skill, count in top_skills:
        pct = (count / len(jobs_table) * 100) if jobs_table else 0
        print(f"  - {skill:<30} {count:>2}/{len(jobs_table)} ({pct:.0f}%)")
    print("=" * 60)

    for job in jobs_table[:5]:
        print(
            f"- {job['title']} @ {job['company']} | "
            f"{job['clean_seniority']} | Exp: {job['min_years_experience']} yrs | "
            f"Est USD: {job['salary_mid_usd_est']} | Auth: {job['work_auth_status']}"
        )