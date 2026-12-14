from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import duckdb

PRIMARY_KEYS: Dict[str, str] = {
    "employees": "emp_id",
    "raw_employees": "emp_id",
    "stg_employees": "emp_id",
    "dim_employees": "emp_id",
    "orders": "order_id",
    "raw_orders": "order_id",
    "stg_orders": "order_id",
    "fct_orders": "order_id",
    "departments": "dept_name",
    "raw_departments": "dept_name",
    "stg_departments": "dept_name",
    "dim_departments": "dept_name",
    "students": "student_id",
    "raw_students": "student_id",
}

EXPECTED_SCHEMAS: Dict[str, List[str]] = {
    "raw_employees": ["emp_id", "name", "department", "role", "salary", "experience", "rating"],
    "raw_orders": ["order_id", "customer", "category", "item", "quantity", "unit_price", "status", "updated_at"],
    "raw_departments": ["dept_name", "dept_head", "floor", "annual_budget"],
    "raw_students": ["student_id", "name", "major", "gpa", "credits", "year", "scholarship"],
}


def _infer_primary_key(table_name: str, columns: List[str]) -> Optional[str]:
    if table_name in PRIMARY_KEYS and PRIMARY_KEYS[table_name] in columns:
        return PRIMARY_KEYS[table_name]
    for col in columns:
        if col.lower() == "id" or col.lower().endswith("_id"):
            return col
    return None


def validate_table_in_con(
    con: duckdb.DuckDBPyConnection,
    table_name: str,
    null_threshold: float = 0.25,
    prev_row_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Run automated DuckDB SQL data quality checks on a single table."""
    safe_name = f'"{table_name.replace(chr(34), "")}"'
    desc_rows = con.execute(f"DESCRIBE {safe_name}").fetchall()
    columns = [r[0] for r in desc_rows]

    row_count = con.execute(f"SELECT COUNT(*) FROM {safe_name}").fetchone()[0]
    pk = _infer_primary_key(table_name, columns)

    checks: List[Dict[str, Any]] = []
    status = "PASS"

    # 1. Row-count anomaly check (empty OR >20% drop from previous run)
    if row_count == 0:
        status = "FAIL"
        checks.append({
            "check": "row_count_non_empty",
            "status": "FAIL",
            "value": 0,
            "message": "Table is empty (0 rows)."
        })
    elif prev_row_count and prev_row_count > 0 and ((prev_row_count - row_count) / prev_row_count) > 0.20:
        drop_pct = round(((prev_row_count - row_count) / prev_row_count) * 100, 1)
        status = "FAIL"
        checks.append({
            "check": "row_count_anomaly",
            "status": "FAIL",
            "value": int(row_count),
            "message": f"Row count dropped by {drop_pct}% ({prev_row_count} -> {row_count}), exceeding 20% threshold."
        })
    else:
        checks.append({
            "check": "row_count_non_empty",
            "status": "PASS",
            "value": int(row_count),
            "message": f"{row_count} rows present."
        })

    # 2. Null ratio check per column
    null_ratios: Dict[str, float] = {}
    high_null_cols: List[str] = []
    if row_count > 0:
        null_exprs = ", ".join(
            [f'SUM(CASE WHEN "{c}" IS NULL THEN 1 ELSE 0 END) * 1.0 / COUNT(*)' for c in columns]
        )
        null_vals = con.execute(f"SELECT {null_exprs} FROM {safe_name}").fetchone()
        for col, ratio in zip(columns, null_vals):
            r_val = round(float(ratio or 0.0), 4)
            null_ratios[col] = r_val
            if r_val > null_threshold:
                high_null_cols.append(f"{col} ({r_val*100:.1f}%)")
            if pk and col == pk and r_val > 0:
                status = "FAIL"

    if high_null_cols:
        if status == "PASS":
            status = "WARN"
        checks.append({
            "check": "null_ratio",
            "status": "WARN",
            "value": null_ratios,
            "message": f"High null ratio in: {', '.join(high_null_cols)}"
        })
    else:
        checks.append({
            "check": "null_ratio",
            "status": "PASS",
            "value": null_ratios,
            "message": "All columns within null threshold."
        })

    # 3. Duplicate primary key check
    duplicate_count = 0
    if pk and row_count > 0:
        duplicate_count = int(
            con.execute(
                f'SELECT COUNT(*) - COUNT(DISTINCT "{pk}") FROM {safe_name}'
            ).fetchone()[0]
        )
        if duplicate_count > 0:
            status = "FAIL"
            checks.append({
                "check": "duplicate_keys",
                "status": "FAIL",
                "primary_key": pk,
                "value": duplicate_count,
                "message": f"Found {duplicate_count} duplicate/null key(s) on '{pk}'."
            })
        else:
            checks.append({
                "check": "duplicate_keys",
                "status": "PASS",
                "primary_key": pk,
                "value": 0,
                "message": f"Primary key '{pk}' is 100% unique."
            })
    else:
        checks.append({
            "check": "duplicate_keys",
            "status": "PASS",
            "primary_key": None,
            "value": 0,
            "message": "No primary key constraint inferred."
        })

    # 4. Schema drift check
    expected = EXPECTED_SCHEMAS.get(table_name)
    if expected:
        missing = [c for c in expected if c not in columns]
        extra = [c for c in columns if c not in expected]
        if missing:
            status = "FAIL"
            checks.append({
                "check": "schema_drift",
                "status": "FAIL",
                "missing": missing,
                "extra": extra,
                "message": f"Schema drift detected: missing {missing}"
            })
        elif extra:
            if status == "PASS":
                status = "WARN"
            checks.append({
                "check": "schema_drift",
                "status": "WARN",
                "missing": [],
                "extra": extra,
                "message": f"Extra columns detected: {extra}"
            })
        else:
            checks.append({
                "check": "schema_drift",
                "status": "PASS",
                "missing": [],
                "extra": [],
                "message": "Matches expected Bronze schema."
            })
    else:
        checks.append({
            "check": "schema_drift",
            "status": "PASS",
            "missing": [],
            "extra": [],
            "message": f"{len(columns)} columns validated."
        })

    return {
        "table_name": table_name,
        "status": status,
        "row_count": int(row_count),
        "column_count": len(columns),
        "primary_key": pk,
        "duplicate_keys": duplicate_count,
        "null_ratios": null_ratios,
        "checks": checks,
    }


def build_quality_summary(scorecards: List[Dict[str, Any]]) -> Dict[str, Any]:
    passed = sum(1 for s in scorecards if s["status"] == "PASS")
    warned = sum(1 for s in scorecards if s["status"] == "WARN")
    failed = sum(1 for s in scorecards if s["status"] == "FAIL")
    overall = "FAIL" if failed > 0 else ("WARN" if warned > 0 else "PASS")
    return {
        "overall_status": overall,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "tables_checked": len(scorecards),
        "passed_count": passed,
        "warned_count": warned,
        "failed_count": failed,
        "scorecards": scorecards,
    }
