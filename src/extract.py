from collections import Counter
from datetime import datetime, timezone
import time
import requests

JOBICY_API_URL = "https://jobicy.com/api/v2/remote-jobs"
HIMALAYAS_SEARCH_URL = "https://himalayas.app/jobs/api/search"

HEADERS = {
    "User-Agent": "remote-bi-job-tracker/1.0 (BI portfolio project)"
}

TARGET_GEOS = ["usa", "europe"]
SEARCH_TAGS = [
    "business intelligence",
    "business analyst",
    "data analyst",
    "analytics engineer",
]

# Strict title whitelist so unrelated roles do not pollute the dataset
TARGET_TITLE_PHRASES = (
    "business intelligence",
    "bi analyst",
    "bi developer",
    "bi engineer",
    "business analyst",
    "data analyst",
    "analytics engineer",
    "reporting analyst",
    "insights analyst",
)

US_LOCATIONS = {
    "united states",
    "usa",
    "us",
    "north america",
    "americas",
}

EUROPE_LOCATIONS = {
    "europe",
    "eu",
    "emea",
    "united kingdom",
    "uk",
    "germany",
    "france",
    "netherlands",
    "spain",
    "portugal",
    "italy",
    "ireland",
    "poland",
    "sweden",
    "switzerland",
    "belgium",
    "austria",
    "denmark",
    "norway",
    "finland",
    "czech republic",
    "czechia",
    "romania",
    "hungary",
    "greece",
    "estonia",
    "croatia",
    "luxembourg",
}


def is_target_role(title: str) -> bool:
    """Return True if the job title matches our target BI/BA/Data roles."""
    normalized = f" {title.lower()} "
    return any(phrase in normalized for phrase in TARGET_TITLE_PHRASES)


def classify_himalayas_market(locations: list[str] | None) -> str | None:
    """Map Himalayas locationRestrictions to usa, europe, usa/europe, or worldwide."""
    if not locations:
        return "worldwide"

    cleaned = {loc.strip().lower() for loc in locations if isinstance(loc, str)}
    if any(w in cleaned for w in ("worldwide", "anywhere", "global")):
        return "worldwide"

    has_us = any(loc in US_LOCATIONS or "united states" in loc for loc in cleaned)
    has_eu = any(loc in EUROPE_LOCATIONS for loc in cleaned)

    if has_us and has_eu:
        return "usa/europe"
    if has_us:
        return "usa"
    if has_eu:
        return "europe"
    return None  # Outside target markets (e.g., India-only or Australia-only)


def parse_timestamp(value: int | float | str | None) -> str:
    """Convert Unix seconds or ISO date strings into a clean ISO UTC string."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return str(value or "")


def fetch_jobicy_jobs() -> list[dict]:
    """Fetch and normalize target remote BI/BA jobs from Jobicy API v2."""
    seen_ids: set[str] = set()
    normalized_jobs: list[dict] = []

    for geo in TARGET_GEOS:
        for tag in SEARCH_TAGS:
            params = {
                "count": 100,
                "geo": geo,
                "tag": f'"{tag}"',
                "order": "match",
            }
            try:
                response = requests.get(
                    JOBICY_API_URL, params=params, headers=HEADERS, timeout=15
                )
                response.raise_for_status()
                jobs = response.json().get("jobs", [])
            except requests.RequestException as exc:
                print(f"[WARN] Jobicy failed for geo='{geo}', tag='{tag}': {exc}")
                continue

            if not isinstance(jobs, list):
                continue

            kept = 0
            for job in jobs:
                raw_id = str(job.get("id", ""))
                title = str(job.get("jobTitle", "")).strip()
                if not raw_id or raw_id in seen_ids or not is_target_role(title):
                    continue

                seen_ids.add(raw_id)
                normalized_jobs.append(
                    {
                        "source_api": "jobicy",
                        "source_job_id": f"jobicy_{raw_id}",
                        "title": title,
                        "company": str(job.get("companyName", "")).strip(),
                        "market": geo,
                        "raw_location": str(job.get("jobGeo", "")).strip(),
                        "raw_level": str(job.get("jobLevel", "")).strip(),
                        "employment_type": ", ".join(job.get("jobType", []))
                        if isinstance(job.get("jobType"), list)
                        else str(job.get("jobType", "")),
                        "salary_min": job.get("salaryMin"),
                        "salary_max": job.get("salaryMax"),
                        "salary_currency": job.get("salaryCurrency") or "",
                        "salary_period": job.get("salaryPeriod") or "",
                        "published_at": parse_timestamp(job.get("pubDate")),
                        "url": str(job.get("url", "")).strip(),
                        "description_html": str(job.get("jobDescription", "")),
                    }
                )
                kept += 1

            print(f"[JOBICY]    geo={geo:<6} | tag='{tag:<21}' -> raw={len(jobs):>3} | kept={kept:>2}")
            time.sleep(1)

    return normalized_jobs


def fetch_himalayas_jobs(max_pages: int = 2) -> list[dict]:
    """Fetch and normalize target remote BI/BA jobs from Himalayas Search API."""
    seen_ids: set[str] = set()
    normalized_jobs: list[dict] = []

    for tag in SEARCH_TAGS:
        for page in range(1, max_pages + 1):
            params = {
                "q": tag,
                "ai_training": "hide",
                "sort": "recent",
                "page": page,
            }
            try:
                response = requests.get(
                    HIMALAYAS_SEARCH_URL, params=params, headers=HEADERS, timeout=15
                )
                response.raise_for_status()
                jobs = response.json().get("jobs", [])
            except requests.RequestException as exc:
                print(f"[WARN] Himalayas failed for tag='{tag}', page={page}: {exc}")
                break

            if not isinstance(jobs, list) or not jobs:
                break

            kept = 0
            for job in jobs:
                raw_id = str(job.get("guid") or job.get("applicationLink") or "")
                title = str(job.get("title", "")).strip()
                if not raw_id or raw_id in seen_ids or not is_target_role(title):
                    continue

                locations = job.get("locationRestrictions") or []
                market = classify_himalayas_market(locations)
                if not market:
                    continue

                seen_ids.add(raw_id)
                seniority_raw = job.get("seniority") or []
                raw_level = (
                    ", ".join(seniority_raw)
                    if isinstance(seniority_raw, list)
                    else str(seniority_raw)
                )

                normalized_jobs.append(
                    {
                        "source_api": "himalayas",
                        "source_job_id": f"himalayas_{raw_id}",
                        "title": title,
                        "company": str(job.get("companyName", "")).strip(),
                        "market": market,
                        "raw_location": ", ".join(locations) if locations else "Worldwide",
                        "raw_level": raw_level,
                        "employment_type": str(job.get("employmentType", "")).strip(),
                        "salary_min": job.get("minSalary"),
                        "salary_max": job.get("maxSalary"),
                        "salary_currency": job.get("currency") or "",
                        "salary_period": job.get("salaryPeriod") or "",
                        "published_at": parse_timestamp(job.get("pubDate")),
                        "url": str(job.get("applicationLink", "")).strip(),
                        "description_html": str(job.get("description") or job.get("excerpt") or ""),
                    }
                )
                kept += 1

            print(f"[HIMALAYAS] page={page:<5} | tag='{tag:<21}' -> raw={len(jobs):>3} | kept={kept:>2}")
            time.sleep(1)

    return normalized_jobs


def extract_all_jobs() -> list[dict]:
    """Run all API extractors and deduplicate identical roles across job boards."""
    combined = fetch_jobicy_jobs() + fetch_himalayas_jobs()

    deduped: list[dict] = []
    seen_company_title: set[tuple[str, str]] = set()

    for job in combined:
        key = (job["company"].lower(), job["title"].lower())
        if key in seen_company_title:
            continue
        seen_company_title.add(key)
        deduped.append(job)

    return deduped


if __name__ == "__main__":
    print("Starting multi-source extraction (Jobicy + Himalayas)...\n")
    all_jobs = extract_all_jobs()

    source_counts = Counter(j["source_api"] for j in all_jobs)
    market_counts = Counter(j["market"] for j in all_jobs)
    level_counts = Counter(j["raw_level"] or "Not specified" for j in all_jobs)
    with_salary = sum(1 for j in all_jobs if j["salary_min"] is not None)

    print("\n" + "=" * 60)
    print(f"Total deduplicated target jobs: {len(all_jobs)}")
    print(f"By source: {dict(source_counts)}")
    print(f"By market: {dict(market_counts)}")
    print(f"With structured salary: {with_salary}/{len(all_jobs)}")
    print(f"Raw seniority breakdown: {dict(level_counts)}")
    print("=" * 60)

    for job in all_jobs[:6]:
        salary = (
            f"{job['salary_min']} - {job['salary_max']} {job['salary_currency']} ({job['salary_period']})"
            if job["salary_min"] is not None
            else "Not listed"
        )
        print(f"- [{job['source_api'].upper()}] {job['title']} @ {job['company']}")
        print(f"  Market: {job['market']} ({job['raw_location']}) | Raw Level: {job['raw_level'] or 'N/A'} | Salary: {salary}")