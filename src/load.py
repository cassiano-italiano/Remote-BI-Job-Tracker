from pathlib import Path
import sqlite3
import pandas as pd

DB_PATH = Path("data/jobs.db")
EXPORTS_DIR = Path("data/exports")
JOBS_CSV_PATH = EXPORTS_DIR / "jobs.csv"
SKILLS_CSV_PATH = EXPORTS_DIR / "job_skills.csv"


def init_db(conn: sqlite3.Connection) -> None:
    """Create normalized jobs and job_skills tables if they do not exist."""
    conn.execute("PRAGMA foreign_keys = ON;")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            source_job_id TEXT PRIMARY KEY,
            source_api TEXT NOT NULL,
            title TEXT NOT NULL,
            role_category TEXT,
            company TEXT,
            market TEXT,
            raw_location TEXT,
            clean_seniority TEXT,
            is_junior_friendly INTEGER,
            employment_type TEXT,
            min_years_experience INTEGER,
            work_auth_status TEXT,
            degree_requirement TEXT,
            salary_min REAL,
            salary_max REAL,
            salary_currency TEXT,
            salary_period TEXT,
            salary_mid_usd_est REAL,
            skills_count INTEGER,
            published_at TEXT,
            first_seen_date TEXT NOT NULL,
            last_seen_date TEXT NOT NULL,
            url TEXT,
            description_text TEXT,
            -- Columns reserved for Tier 1 AI ATS Evaluation
            ai_technical_score INTEGER,
            ai_responsibilities_score INTEGER,
            ai_keyword_score INTEGER,
            ai_overall_score INTEGER,
            ai_competitiveness TEXT,
            ai_remote_eligibility TEXT,
            ai_top_strengths TEXT,
            ai_critical_gaps TEXT,
            ai_priority_keywords TEXT,
            ai_validate_with_candidate TEXT,
            ai_must_do TEXT,
            ai_verdict_summary TEXT,
            ai_evaluated_at TEXT
        );
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS job_skills (
            source_job_id TEXT NOT NULL,
            skill TEXT NOT NULL,
            skill_category TEXT NOT NULL,
            PRIMARY KEY (source_job_id, skill),
            FOREIGN KEY (source_job_id) REFERENCES jobs(source_job_id)
        );
        """
    )
    conn.commit()


def load_jobs_to_sqlite(
    jobs: list[dict],
    job_skills: list[dict],
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """Upsert jobs and skills into SQLite while preserving history and AI scores."""
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        init_db(conn)

        existing_ids = {
            row[0] for row in conn.execute("SELECT source_job_id FROM jobs").fetchall()
        }

        new_jobs = 0
        updated_jobs = 0

        for job in jobs:
            job_id = job["source_job_id"]
            if job_id in existing_ids:
                updated_jobs += 1
            else:
                new_jobs += 1

            conn.execute(
                """
                INSERT INTO jobs (
                    source_job_id, source_api, title, role_category, company,
                    market, raw_location, clean_seniority, is_junior_friendly,
                    employment_type, min_years_experience, work_auth_status,
                    degree_requirement, salary_min, salary_max, salary_currency,
                    salary_period, salary_mid_usd_est, skills_count, published_at,
                    first_seen_date, last_seen_date, url, description_text
                ) VALUES (
                    :source_job_id, :source_api, :title, :role_category, :company,
                    :market, :raw_location, :clean_seniority, :is_junior_friendly,
                    :employment_type, :min_years_experience, :work_auth_status,
                    :degree_requirement, :salary_min, :salary_max, :salary_currency,
                    :salary_period, :salary_mid_usd_est, :skills_count, :published_at,
                    :scraped_date, :scraped_date, :url, :description_text
                )
                ON CONFLICT(source_job_id) DO UPDATE SET
                    last_seen_date = excluded.last_seen_date,
                    clean_seniority = excluded.clean_seniority,
                    is_junior_friendly = excluded.is_junior_friendly,
                    min_years_experience = excluded.min_years_experience,
                    work_auth_status = excluded.work_auth_status,
                    salary_min = COALESCE(excluded.salary_min, jobs.salary_min),
                    salary_max = COALESCE(excluded.salary_max, jobs.salary_max),
                    salary_currency = COALESCE(NULLIF(excluded.salary_currency, ''), jobs.salary_currency),
                    salary_period = COALESCE(NULLIF(excluded.salary_period, ''), jobs.salary_period),
                    salary_mid_usd_est = COALESCE(excluded.salary_mid_usd_est, jobs.salary_mid_usd_est),
                    skills_count = excluded.skills_count,
                    description_text = COALESCE(NULLIF(excluded.description_text, ''), jobs.description_text);
                """,
                {
                    **job,
                    "is_junior_friendly": int(bool(job.get("is_junior_friendly"))),
                    "description_text": job.get("description_text", ""),
                },
            )

        for row in job_skills:
            conn.execute(
                """
                INSERT OR IGNORE INTO job_skills (source_job_id, skill, skill_category)
                VALUES (:source_job_id, :skill, :skill_category);
                """,
                row,
            )

        conn.commit()
        total_jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        total_skills = conn.execute("SELECT COUNT(*) FROM job_skills").fetchone()[0]

    return {
        "new_jobs": new_jobs,
        "updated_jobs": updated_jobs,
        "total_jobs_in_db": total_jobs,
        "total_skill_rows_in_db": total_skills,
    }


def export_csvs_for_powerbi(
    db_path: Path = DB_PATH,
    jobs_csv_path: Path = JOBS_CSV_PATH,
    skills_csv_path: Path = SKILLS_CSV_PATH,
) -> None:
    """Export clean, BI-ready CSV tables (excluding raw description_text)."""
    jobs_csv_path.parent.mkdir(parents=True, exist_ok=True)

    jobs_query = """
        SELECT
            source_job_id,
            source_api,
            title,
            role_category,
            company,
            market,
            raw_location,
            clean_seniority,
            is_junior_friendly,
            employment_type,
            min_years_experience,
            work_auth_status,
            degree_requirement,
            salary_min,
            salary_max,
            salary_currency,
            salary_period,
            salary_mid_usd_est,
            skills_count,
            published_at,
            first_seen_date,
            last_seen_date,
            CAST(julianday(last_seen_date) - julianday(first_seen_date) + 1 AS INTEGER) AS days_open,
            url,
            ai_technical_score,
            ai_responsibilities_score,
            ai_keyword_score,
            ai_overall_score,
            ai_competitiveness,
            ai_remote_eligibility,
            ai_top_strengths,
            ai_critical_gaps,
            ai_priority_keywords,
            ai_validate_with_candidate,
            ai_must_do,
            ai_verdict_summary,
            ai_evaluated_at
        FROM jobs
        ORDER BY last_seen_date DESC, published_at DESC;
    """

    skills_query = """
        SELECT source_job_id, skill, skill_category
        FROM job_skills
        ORDER BY source_job_id, skill;
    """

    with sqlite3.connect(db_path) as conn:
        jobs_df = pd.read_sql_query(jobs_query, conn)
        skills_df = pd.read_sql_query(skills_query, conn)

    jobs_df.to_csv(jobs_csv_path, index=False, encoding="utf-8-sig")
    skills_df.to_csv(skills_csv_path, index=False, encoding="utf-8-sig")
    print(f"[EXPORT] Wrote {len(jobs_df)} rows -> {jobs_csv_path}")
    print(f"[EXPORT] Wrote {len(skills_df)} rows -> {skills_csv_path}")