# Agent Spark 4 output (separate from baseline)

**Do not overwrite** `jobs/spark4_events_etl/` — that folder is the **baseline / canary reference**.

After CONVERT TO SPARK 4 and user approval, `push_spark_job_to_github` writes here:

- `events_etl_spark4.py` — agent-generated or reviewed conversion
- `job.meta.yaml` — optional metadata

GitHub path (repo-relative):

`spark-migration-demo/jobs/spark4_events_etl_agent/events_etl_spark4.py`

Deploy on CDE with `github_path` pointing at this file and job name `spark4-events-etl-agent` (see `cde_jobs.yaml`).
