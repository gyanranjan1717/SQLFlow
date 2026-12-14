import os
import re
import time
import uuid
import shutil
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import pandas as pd

from .datasets import SAMPLE_DATASETS
from .quality import validate_table_in_con, build_quality_summary

BASE_DIR = os.path.dirname(os.path.dirname(__file__))
WAREHOUSE_PATH = os.path.join(BASE_DIR, "warehouse.duckdb")
DBT_PROJECT_DIR = os.path.join(BASE_DIR, "dbt_project")
EXPORT_DIR = os.path.join(BASE_DIR, "exports")

MAX_R2_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety cap for free-tier R2


def _safe_ident(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "", name)
    if not cleaned:
        raise ValueError("Invalid SQL identifier")
    return cleaned


def _ensure_metadata_table(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_runs (
            run_id VARCHAR PRIMARY KEY,
            trigger_type VARCHAR,
            status VARCHAR,
            rows_ingested INTEGER,
            rows_inserted INTEGER DEFAULT 0,
            rows_updated INTEGER DEFAULT 0,
            rows_skipped INTEGER DEFAULT 0,
            watermark_ts VARCHAR,
            models_built INTEGER,
            duration_ms DOUBLE,
            quality_status VARCHAR,
            alert_sent BOOLEAN DEFAULT FALSE,
            details VARCHAR,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    for col_def in [
        "rows_inserted INTEGER DEFAULT 0",
        "rows_updated INTEGER DEFAULT 0",
        "rows_skipped INTEGER DEFAULT 0",
        "watermark_ts VARCHAR",
        "alert_sent BOOLEAN DEFAULT FALSE",
    ]:
        try:
            con.execute(f"ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS {col_def}")
        except Exception:
            pass


def _send_quality_alert(webhook_url: Optional[str], run_id: str, quality_report: Dict[str, Any]) -> bool:
    """Send a Slack/Webhook alert when Bronze -> Silver quality gate fails."""
    target = webhook_url or os.getenv("ALERT_WEBHOOK_URL")
    if not target:
        return False
    try:
        import httpx
        failed_tables = [
            f"{sc['table_name']} ({sc['status']})"
            for sc in quality_report.get("scorecards", [])
            if sc.get("status") == "FAIL"
        ]
        payload = {
            "text": (
                f":rotating_light: *SQLFlow Quality Gate FAILED* (Run `{run_id}`)\n"
                f"Blocked promotion to Silver/Gold.\n"
                f"Failed tables: {', '.join(failed_tables) or 'Unknown'}"
            ),
            "run_id": run_id,
            "overall_status": quality_report.get("overall_status"),
            "failed_tables": failed_tables,
        }
        res = httpx.post(target, json=payload, timeout=5.0)
        return 200 <= res.status_code < 300
    except Exception:
        return False


def seed_bronze_tables(custom_tables: Optional[Dict[str, List[Dict[str, Any]]]] = None) -> Tuple[int, List[str]]:
    """Persist raw_* Bronze tables from SAMPLE_DATASETS and any custom tables into warehouse.duckdb."""
    con = duckdb.connect(WAREHOUSE_PATH)
    total_rows = 0
    bronze_names: List[str] = []
    try:
        _ensure_metadata_table(con)
        for name, rows in SAMPLE_DATASETS.items():
            if not rows:
                continue
            raw_name = f"raw_{_safe_ident(name)}"
            df = pd.DataFrame(rows)
            if name == "orders" and "updated_at" not in df.columns:
                df["updated_at"] = "2026-01-01 00:00:00"
            con.register("_tmp_seed_df", df)
            con.execute(f'CREATE OR REPLACE TABLE "{raw_name}" AS SELECT * FROM _tmp_seed_df')
            total_rows += len(df)
            bronze_names.append(raw_name)

        if custom_tables:
            for name, rows in custom_tables.items():
                if not rows:
                    continue
                safe = _safe_ident(name)
                if safe.startswith(("raw_", "stg_", "dim_", "fct_")):
                    continue
                raw_name = f"raw_{safe}"
                df = pd.DataFrame(rows)
                con.register("_tmp_seed_df", df)
                con.execute(f'CREATE OR REPLACE TABLE "{raw_name}" AS SELECT * FROM _tmp_seed_df')
                total_rows += len(df)
                bronze_names.append(raw_name)
    finally:
        con.close()
    return total_rows, bronze_names


def validate_bronze_layer(
    custom_tables: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    seed_first: bool = True,
    prev_row_counts: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Run automated DuckDB SQL quality checks on all Bronze (raw_*) tables."""
    if seed_first:
        seed_bronze_tables(custom_tables=custom_tables)
    con = duckdb.connect(WAREHOUSE_PATH)
    try:
        tables = [
            r[0]
            for r in con.execute("SHOW TABLES").fetchall()
            if r[0].startswith("raw_")
        ]
        prev_map = prev_row_counts or {}
        scorecards = [
            validate_table_in_con(con, t, prev_row_count=prev_map.get(t))
            for t in sorted(tables)
        ]
        return build_quality_summary(scorecards)
    finally:
        con.close()


def _compute_cdc_metrics_before(con: duckdb.DuckDBPyConnection) -> Tuple[Optional[str], set, pd.DataFrame]:
    tbls = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    raw_df = con.execute('SELECT order_id, CAST(updated_at AS VARCHAR) AS updated_at FROM "raw_orders"').df() if "raw_orders" in tbls else pd.DataFrame()
    if "fct_orders" not in tbls:
        return None, set(), raw_df
    cols = {c[0] for c in con.execute('DESCRIBE "fct_orders"').fetchall()}
    if "updated_at" not in cols:
        return "__FULL_REFRESH__", set(), raw_df
    wm_row = con.execute('SELECT CAST(MAX(updated_at) AS VARCHAR) FROM "fct_orders"').fetchone()
    prev_wm = wm_row[0] if wm_row and wm_row[0] else None
    existing_ids = {int(r[0]) for r in con.execute('SELECT order_id FROM "fct_orders"').fetchall() if r[0] is not None}
    return prev_wm, existing_ids, raw_df


def run_elt_pipeline(
    trigger_type: str = "manual",
    custom_tables: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    webhook_url: Optional[str] = None,
    seed_bronze: bool = True,
) -> Dict[str, Any]:
    """Execute Bronze seeding -> Quality validation (blocking on FAIL) -> Incremental dbt Silver & Gold -> Log run."""
    start_time = time.time()
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    # Capture prior Bronze row counts for >20% drop anomaly detection
    prev_counts: Dict[str, int] = {}
    if os.path.exists(WAREHOUSE_PATH):
        con_prev = duckdb.connect(WAREHOUSE_PATH)
        try:
            for (t_name,) in con_prev.execute("SHOW TABLES").fetchall():
                if t_name.startswith("raw_"):
                    prev_counts[t_name] = int(con_prev.execute(f'SELECT COUNT(*) FROM "{t_name}"').fetchone()[0])
        finally:
            con_prev.close()

    if seed_bronze:
        rows_ingested, bronze_tables = seed_bronze_tables(custom_tables=custom_tables)
    else:
        con_cnt = duckdb.connect(WAREHOUSE_PATH)
        try:
            bronze_tables = [r[0] for r in con_cnt.execute("SHOW TABLES").fetchall() if r[0].startswith("raw_")]
            rows_ingested = sum(int(con_cnt.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]) for t in bronze_tables)
        finally:
            con_cnt.close()

    quality_report = validate_bronze_layer(custom_tables=None, seed_first=False, prev_row_counts=prev_counts)
    quality_status = quality_report["overall_status"]

    models_built = 0
    rows_inserted = 0
    rows_updated = 0
    rows_skipped = 0
    watermark_ts: Optional[str] = None
    alert_sent = False
    status = "SUCCESS"
    details = f"Checked {len(bronze_tables)} Bronze tables ({rows_ingested} rows)."

    if quality_status == "FAIL":
        status = "BLOCKED_BY_QUALITY_GATE"
        alert_sent = _send_quality_alert(webhook_url, run_id, quality_report)
        details += " Promotion to Silver/Gold BLOCKED by Quality Gate."
        if alert_sent:
            details += " Webhook alert sent."
    else:
        con_cdc = duckdb.connect(WAREHOUSE_PATH)
        try:
            prev_wm, existing_ids, raw_orders_df = _compute_cdc_metrics_before(con_cdc)
        finally:
            con_cdc.close()

        need_full_refresh = prev_wm == "__FULL_REFRESH__"
        if need_full_refresh:
            prev_wm = None

        if not raw_orders_df.empty:
            if prev_wm:
                changed_df = raw_orders_df[raw_orders_df["updated_at"].astype(str) > str(prev_wm)]
            else:
                changed_df = raw_orders_df
            rows_skipped = int(len(raw_orders_df) - len(changed_df))
            for oid in changed_df["order_id"].dropna().astype(int).tolist():
                if oid in existing_ids:
                    rows_updated += 1
                else:
                    rows_inserted += 1

        # Run dbt-duckdb models (Silver -> Gold with incremental orders)
        os.environ["DBT_DUCKDB_PATH"] = WAREHOUSE_PATH
        try:
            from dbt.cli.main import dbtRunner

            dbt = dbtRunner()
            cli_args = [
                "run",
                "--project-dir",
                DBT_PROJECT_DIR,
                "--profiles-dir",
                DBT_PROJECT_DIR,
            ]
            if need_full_refresh:
                cli_args.append("--full-refresh")
            res = dbt.invoke(cli_args)
            if res.success:
                models_built = len(res.result) if res.result else 6
                details += (
                    f" Built {models_built} dbt models "
                    f"(CDC orders: +{rows_inserted} inserted, ~{rows_updated} updated, ={rows_skipped} skipped)."
                )
            else:
                status = "FAILED"
                err_msgs = [str(r.message) for r in (res.result or []) if getattr(r, "status", "") == "error"]
                details += f" dbt run error: {'; '.join(err_msgs) or str(res.exception)}"
        except Exception as e:
            status = "FAILED"
            details += f" dbt invocation error: {str(e)}"

        con_wm = duckdb.connect(WAREHOUSE_PATH)
        try:
            tbls = {r[0] for r in con_wm.execute("SHOW TABLES").fetchall()}
            if "fct_orders" in tbls:
                wm_res = con_wm.execute('SELECT CAST(MAX(updated_at) AS VARCHAR) FROM "fct_orders"').fetchone()
                watermark_ts = wm_res[0] if wm_res and wm_res[0] else None
        finally:
            con_wm.close()

    duration_ms = round((time.time() - start_time) * 1000.0, 2)

    # Log run metadata into DuckDB
    con = duckdb.connect(WAREHOUSE_PATH)
    try:
        _ensure_metadata_table(con)
        con.execute(
            """
            INSERT INTO pipeline_runs (
                run_id, trigger_type, status, rows_ingested,
                rows_inserted, rows_updated, rows_skipped, watermark_ts,
                models_built, duration_ms, quality_status, alert_sent, details
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                run_id, trigger_type, status, rows_ingested,
                rows_inserted, rows_updated, rows_skipped, watermark_ts,
                models_built, duration_ms, quality_status, alert_sent, details,
            ],
        )
    finally:
        con.close()

    return {
        "success": status == "SUCCESS",
        "run_id": run_id,
        "trigger_type": trigger_type,
        "status": status,
        "rows_ingested": rows_ingested,
        "rows_inserted": rows_inserted,
        "rows_updated": rows_updated,
        "rows_skipped": rows_skipped,
        "watermark_ts": watermark_ts,
        "models_built": models_built,
        "duration_ms": duration_ms,
        "quality_status": quality_status,
        "alert_sent": alert_sent,
        "quality": quality_report,
        "details": details,
        "tables": get_warehouse_tables(),
    }


def ensure_warehouse_initialized() -> None:
    """Initialize warehouse.duckdb on startup if it has not been built yet."""
    needs_build = not os.path.exists(WAREHOUSE_PATH)
    if not needs_build:
        try:
            con = duckdb.connect(WAREHOUSE_PATH)
            tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
            con.close()
            if "fct_orders" not in tables or "dim_employees" not in tables:
                needs_build = True
        except Exception:
            needs_build = True

    if needs_build:
        run_elt_pipeline(trigger_type="startup")


def _table_layer(name: str) -> str:
    if name.startswith("raw_"):
        return "bronze"
    if name.startswith("stg_"):
        return "silver"
    if name.startswith(("dim_", "fct_")):
        return "gold"
    return "metadata"


def get_warehouse_tables() -> List[Dict[str, Any]]:
    """List Bronze, Silver, and Gold tables in warehouse.duckdb with row counts & columns."""
    if not os.path.exists(WAREHOUSE_PATH):
        return []
    con = duckdb.connect(WAREHOUSE_PATH)
    result: List[Dict[str, Any]] = []
    try:
        tbls = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
        for t in sorted(tbls):
            if t == "pipeline_runs":
                continue
            layer = _table_layer(t)
            row_count = int(con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
            cols = [
                {"name": c[0], "type": c[1]}
                for c in con.execute(f'DESCRIBE "{t}"').fetchall()
            ]
            result.append({
                "table_name": t,
                "layer": layer,
                "row_count": row_count,
                "columns": cols,
            })
    finally:
        con.close()
    return result


def load_warehouse_dataframes() -> Dict[str, pd.DataFrame]:
    """Load Bronze/Silver/Gold tables from warehouse.duckdb as DataFrames for ExecutionEngine."""
    if not os.path.exists(WAREHOUSE_PATH):
        return {}
    con = duckdb.connect(WAREHOUSE_PATH)
    dfs: Dict[str, pd.DataFrame] = {}
    try:
        tbls = [r[0] for r in con.execute("SHOW TABLES").fetchall()]
        for t in tbls:
            if t == "pipeline_runs":
                continue
            dfs[t] = con.execute(f'SELECT * FROM "{t}"').df()
    finally:
        con.close()
    return dfs


def get_pipeline_runs(limit: int = 20) -> List[Dict[str, Any]]:
    """Fetch recent ETL pipeline run logs from warehouse.duckdb."""
    if not os.path.exists(WAREHOUSE_PATH):
        return []
    con = duckdb.connect(WAREHOUSE_PATH)
    try:
        tbls = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        if "pipeline_runs" not in tbls:
            return []
        _ensure_metadata_table(con)
        df = con.execute(
            "SELECT run_id, trigger_type, status, rows_ingested, "
            "COALESCE(rows_inserted, 0) AS rows_inserted, "
            "COALESCE(rows_updated, 0) AS rows_updated, "
            "COALESCE(rows_skipped, 0) AS rows_skipped, "
            "watermark_ts, models_built, duration_ms, quality_status, "
            "COALESCE(alert_sent, FALSE) AS alert_sent, "
            "details, CAST(created_at AS VARCHAR) AS created_at "
            "FROM pipeline_runs ORDER BY created_at DESC LIMIT ?",
            [limit],
        ).df()
        return df.to_dict(orient="records")
    finally:
        con.close()


def is_r2_configured() -> bool:
    return all([
        os.getenv("R2_ENDPOINT_URL"),
        os.getenv("R2_ACCESS_KEY_ID"),
        os.getenv("R2_SECRET_ACCESS_KEY"),
        os.getenv("R2_BUCKET_NAME"),
    ])


def export_table_to_parquet(
    table_name: str,
    partition_by: Optional[str] = None,
    upload_to_r2: bool = False,
) -> Dict[str, Any]:
    """Export a warehouse table to Parquet (optionally partitioned) and optionally upload to Cloudflare R2."""
    safe_table = _safe_ident(table_name)
    os.makedirs(EXPORT_DIR, exist_ok=True)

    con = duckdb.connect(WAREHOUSE_PATH)
    try:
        tbls = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        if safe_table not in tbls:
            raise ValueError(f"Table '{safe_table}' not found in warehouse.duckdb")

        cols = [c[0] for c in con.execute(f'DESCRIBE "{safe_table}"').fetchall()]
        row_count = int(con.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()[0])

        if partition_by:
            safe_part = _safe_ident(partition_by)
            if safe_part not in cols:
                raise ValueError(f"Partition column '{safe_part}' not found in '{safe_table}'")
            out_dir = os.path.join(EXPORT_DIR, f"{safe_table}_partitioned")
            if os.path.exists(out_dir):
                shutil.rmtree(out_dir)
            con.execute(
                f"COPY (SELECT * FROM \"{safe_table}\") TO '{out_dir.replace(chr(92), '/')}' "
                f"(FORMAT PARQUET, PARTITION_BY ({safe_part}), OVERWRITE_OR_IGNORE 1)"
            )
            exported_files = []
            for root, _, files in os.walk(out_dir):
                for f in files:
                    if f.endswith(".parquet"):
                        exported_files.append(os.path.join(root, f))
            export_path = out_dir
        else:
            out_file = os.path.join(EXPORT_DIR, f"{safe_table}.parquet")
            con.execute(
                f"COPY (SELECT * FROM \"{safe_table}\") TO '{out_file.replace(chr(92), '/')}' "
                "(FORMAT PARQUET, COMPRESSION ZSTD)"
            )
            exported_files = [out_file]
            export_path = out_file
    finally:
        con.close()

    total_bytes = sum(os.path.getsize(p) for p in exported_files)
    r2_uploaded: List[str] = []
    r2_status = "skipped"

    if upload_to_r2:
        if not is_r2_configured():
            r2_status = "not_configured"
        elif total_bytes > MAX_R2_UPLOAD_BYTES:
            r2_status = f"skipped_size_limit_exceeded ({total_bytes} bytes > {MAX_R2_UPLOAD_BYTES})"
        else:
            import boto3
            import httpx
            from botocore.config import Config

            s3 = boto3.client(
                "s3",
                endpoint_url=os.getenv("R2_ENDPOINT_URL"),
                aws_access_key_id=os.getenv("R2_ACCESS_KEY_ID"),
                aws_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY"),
                region_name="auto",
                config=Config(
                    signature_version="s3v4",
                    request_checksum_calculation="when_required",
                    response_checksum_validation="when_required",
                ),
            )
            bucket = os.getenv("R2_BUCKET_NAME")
            for fpath in exported_files:
                if partition_by:
                    rel = os.path.relpath(fpath, export_path).replace("\\", "/")
                    key = f"gold/{safe_table}/{rel}"
                else:
                    key = f"gold/{safe_table}/{safe_table}.parquet"
                presigned_url = s3.generate_presigned_url(
                    "put_object",
                    Params={"Bucket": bucket, "Key": key},
                    ExpiresIn=300,
                )
                with open(fpath, "rb") as fh:
                    put_res = httpx.put(presigned_url, content=fh.read(), timeout=30.0)
                    put_res.raise_for_status()
                r2_uploaded.append(key)
            r2_status = "uploaded"

    return {
        "success": True,
        "table_name": safe_table,
        "row_count": row_count,
        "partition_by": partition_by,
        "file_count": len(exported_files),
        "total_bytes": total_bytes,
        "local_path": export_path,
        "r2_status": r2_status,
        "r2_keys": r2_uploaded,
        "r2_configured": is_r2_configured(),
    }
