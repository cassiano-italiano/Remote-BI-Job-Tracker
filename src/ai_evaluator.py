import os
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, Field, ValidationError

DB_PATH = Path("data/jobs.db")
PROFILE_PATH = Path("config/candidate_profile.md")
MODEL_ID = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = """You are a senior Technical Recruiter and ATS (Applicant Tracking System) specialist evaluating remote international Business Intelligence, Business Analyst, Data Analyst, and Analytics Engineer candidates.

OBJECTIVE
Compare the provided CANDIDATE PROFILE against the JOB DESCRIPTION. Produce an analytical estimate of alignment, identify strengths, gaps, and high-priority ATS keywords, and flag any skills requiring candidate confirmation.

INTEGRITY RULE (STRICT)
- Never invent, assume, or exaggerate experience, tools, certifications, seniority, or metrics not explicitly supported by the CANDIDATE PROFILE.
- Only mark a skill as matched when clear evidence exists in the profile.
- If a required skill is missing, classify it under `critical_gaps`.
- If a skill seems plausible from the candidate's background but lacks explicit proof, place it under `validate_with_candidate`.
- Scores (0-100) are analytical estimates for triage, not official employer ATS scores.

EVALUATION RULES
1. Extract mandatory vs. preferred technical skills, domain responsibilities, and seniority expectations.
2. Check for hard geographic/work-authorization knockouts (e.g., "US citizens only", "must reside in EU/UK", "no sponsorship") relative to a remote candidate based in Latin America (Brazil).
3. Return ONLY valid JSON adhering to the provided schema."""


class ATSEvaluation(BaseModel):
    technical_score: int = Field(ge=0, le=100)
    responsibilities_score: int = Field(ge=0, le=100)
    keyword_score: int = Field(ge=0, le=100)
    overall_score: int = Field(ge=0, le=100)
    competitiveness: Literal["High", "Medium", "Low"]
    remote_eligibility: Literal[
        "Eligible / Worldwide",
        "Unclear (Verify)",
        "Restricted (Local Auth Only)",
    ]
    top_strengths: list[str] = Field(max_length=3)
    critical_gaps: list[str] = Field(max_length=3)
    priority_keywords_to_highlight: list[str] = Field(max_length=5)
    validate_with_candidate: list[str] = Field(max_length=3)
    must_do_before_applying: str
    verdict_summary: str


def evaluate_unscored_jobs(
    db_path: Path = DB_PATH,
    profile_path: Path = PROFILE_PATH,
    max_jobs_per_run: int = 15,
    sleep_seconds: float = 5.0,
) -> int:
    """Run AI ATS evaluation only on SQLite jobs that have not been scored yet."""
    load_dotenv(override=True)

    if not os.getenv("GEMINI_API_KEY"):
        print("[WARN] GEMINI_API_KEY not found. Skipping AI ATS evaluation.")
        return 0

    if not profile_path.exists():
        print(f"[WARN] Candidate profile missing at {profile_path}. Skipping AI evaluation.")
        return 0

    candidate_profile = profile_path.read_text(encoding="utf-8").strip()

    # Explicit 60s timeout and 1 attempt prevent silent SDK stalls on 429 responses
    client = genai.Client(
        http_options=types.HttpOptions(
            timeout=60_000,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
    )

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        pending_jobs = conn.execute(
            """
            SELECT source_job_id, title, company, raw_location, description_text
            FROM jobs
            WHERE ai_evaluated_at IS NULL
              AND description_text IS NOT NULL
              AND TRIM(description_text) != ''
            ORDER BY last_seen_date DESC, published_at DESC
            LIMIT ?;
            """,
            (max_jobs_per_run,),
        ).fetchall()

        if not pending_jobs:
            print("[AI] All jobs in SQLite are already evaluated.")
            return 0

        print(f"[AI] Evaluating {len(pending_jobs)} unscored jobs using {MODEL_ID}...")
        evaluated_count = 0

        for idx, job in enumerate(pending_jobs, start=1):
            user_prompt = (
                f"=== CANDIDATE PROFILE ===\n{candidate_profile}\n\n"
                f"=== JOB LISTING ===\n"
                f"Title: {job['title']}\n"
                f"Company: {job['company']}\n"
                f"Listed Location: {job['raw_location']}\n\n"
                f"Job Description:\n{job['description_text'][:8000]}"
            )

            result = None
            hit_quota_limit = False

            for attempt in range(1, 4):  # Up to 3 attempts for temporary 503 spikes
                try:
                    response = client.models.generate_content(
                        model=MODEL_ID,
                        contents=user_prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            response_mime_type="application/json",
                            response_schema=ATSEvaluation,
                        ),
                    )
                    result = ATSEvaluation.model_validate_json(response.text)
                    break
                except (APIError, ValidationError, ValueError) as exc:
                    err_text = str(exc)
                    if "429" in err_text or "RESOURCE_EXHAUSTED" in err_text:
                        print(f"[WARN] Hit Gemini API rate/quota limit: {exc}")
                        hit_quota_limit = True
                        break
                    if ("503" in err_text or "UNAVAILABLE" in err_text) and attempt < 3:
                        wait = attempt * 6
                        print(
                            f"[WARN] Temporary 503 for {job['title']} (attempt {attempt}/3). "
                            f"Retrying in {wait}s..."
                        )
                        time.sleep(wait)
                        continue
                    print(
                        f"[WARN] AI evaluation failed for {job['title']} @ {job['company']}: {exc}"
                    )
                    break

            if hit_quota_limit:
                print("[WARN] Stopping batch early to preserve quota.")
                break
            if result is None:
                continue

            evaluated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                """
                UPDATE jobs
                SET ai_technical_score = ?,
                    ai_responsibilities_score = ?,
                    ai_keyword_score = ?,
                    ai_overall_score = ?,
                    ai_competitiveness = ?,
                    ai_remote_eligibility = ?,
                    ai_top_strengths = ?,
                    ai_critical_gaps = ?,
                    ai_priority_keywords = ?,
                    ai_validate_with_candidate = ?,
                    ai_must_do = ?,
                    ai_verdict_summary = ?,
                    ai_evaluated_at = ?
                WHERE source_job_id = ?;
                """,
                (
                    result.technical_score,
                    result.responsibilities_score,
                    result.keyword_score,
                    result.overall_score,
                    result.competitiveness,
                    result.remote_eligibility,
                    "; ".join(result.top_strengths),
                    "; ".join(result.critical_gaps),
                    "; ".join(result.priority_keywords_to_highlight),
                    "; ".join(result.validate_with_candidate),
                    result.must_do_before_applying,
                    result.verdict_summary,
                    evaluated_at,
                    job["source_job_id"],
                ),
            )
            conn.commit()
            evaluated_count += 1
            print(
                f"[AI] ({idx}/{len(pending_jobs)}) {job['title']} @ {job['company']} "
                f"-> Overall: {result.overall_score}% | {result.competitiveness} | {result.remote_eligibility}"
            )

            if idx < len(pending_jobs):
                time.sleep(sleep_seconds)

    client.close()
    return evaluated_count


if __name__ == "__main__":
    count = evaluate_unscored_jobs()
    print(f"\nAI ATS evaluation finished. Jobs scored: {count}")