from ai_evaluator import evaluate_unscored_jobs
from extract import extract_all_jobs
from load import DB_PATH, export_csvs_for_powerbi, load_jobs_to_sqlite  # <-- 1. Added DB_PATH
from transform import transform_jobs


def run_pipeline() -> None:
    """Execute Extract -> Transform -> Load -> AI ATS Evaluation -> CSV Export."""
    print("=== [1/4] EXTRACT: Fetching remote US & Europe BI/BA jobs ===")
    raw_jobs = extract_all_jobs()

    stats = None
    if raw_jobs:
        print("\n=== [2/4] TRANSFORM: Cleaning text, skills, and ATS filters ===")
        clean_jobs, job_skills = transform_jobs(raw_jobs)
        print(
            f"[TRANSFORM] Prepared {len(clean_jobs)} jobs and "
            f"{len(job_skills)} skill rows."
        )

        print("\n=== [3/4] LOAD: Upserting jobs and skills into SQLite ===")
        stats = load_jobs_to_sqlite(clean_jobs, job_skills)
    else:
        print("[WARN] No target jobs returned from APIs. Continuing to AI & Export.")

    # <-- 2. Put the 3-line check right here (4 spaces indent)
    if not DB_PATH.exists():
        print("[WARN] Database not initialized yet and no jobs fetched. Skipping Step 4.")
        return

    print("\n=== [4/4] AI ATS EVALUATE & EXPORT: Scoring unseen jobs for Power BI ===")
    scored_count = evaluate_unscored_jobs()
    export_csvs_for_powerbi()

    print("\n" + "=" * 60)
    print("PIPELINE RUN COMPLETE")
    if stats:
        print(f"New jobs inserted:        {stats['new_jobs']}")
        print(f"Existing jobs refreshed:  {stats['updated_jobs']}")
        print(f"Total jobs in SQLite DB:  {stats['total_jobs_in_db']}")
        print(f"Total skill rows in DB:   {stats['total_skill_rows_in_db']}")
    print(f"New jobs AI-evaluated:    {scored_count}")
    print("=" * 60)


if __name__ == "__main__":
    run_pipeline()