from extract import extract_all_jobs
from load import export_csvs_for_powerbi, load_jobs_to_sqlite
from transform import transform_jobs


def run_pipeline() -> None:
    """Execute the end-to-end Extract -> Transform -> Load job market pipeline."""
    print("=== [1/3] EXTRACT: Fetching remote US & Europe BI/BA jobs ===")
    raw_jobs = extract_all_jobs()
    if not raw_jobs:
        print("[WARN] No target jobs returned from APIs. Exiting cleanly.")
        return

    print("\n=== [2/3] TRANSFORM: Cleaning text, skills, and ATS filters ===")
    clean_jobs, job_skills = transform_jobs(raw_jobs)
    print(
        f"[TRANSFORM] Prepared {len(clean_jobs)} jobs and "
        f"{len(job_skills)} skill rows."
    )

    print("\n=== [3/3] LOAD: Saving to SQLite and exporting Power BI CSVs ===")
    stats = load_jobs_to_sqlite(clean_jobs, job_skills)
    export_csvs_for_powerbi()

    print("\n" + "=" * 60)
    print("PIPELINE RUN COMPLETE")
    print(f"New jobs inserted:        {stats['new_jobs']}")
    print(f"Existing jobs refreshed:  {stats['updated_jobs']}")
    print(f"Total jobs in SQLite DB:  {stats['total_jobs_in_db']}")
    print(f"Total skill rows in DB:   {stats['total_skill_rows_in_db']}")
    print("=" * 60)


if __name__ == "__main__":
    run_pipeline()