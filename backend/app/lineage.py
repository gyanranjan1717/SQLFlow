import os
import re
from typing import Any, Dict, List, Optional
import sqlglot
from sqlglot import exp
from sqlglot.lineage import lineage

DBT_MODELS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "dbt_project", "models")

# Static schemas for Bronze/Silver models so sqlglot.lineage can qualify star/column refs accurately
WAREHOUSE_SCHEMAS: Dict[str, Dict[str, str]] = {
    "raw_employees": {
        "emp_id": "INT", "name": "VARCHAR", "department": "VARCHAR",
        "role": "VARCHAR", "salary": "DOUBLE", "experience": "INT", "rating": "DOUBLE"
    },
    "raw_orders": {
        "order_id": "INT", "customer": "VARCHAR", "category": "VARCHAR",
        "item": "VARCHAR", "quantity": "INT", "unit_price": "DOUBLE", "status": "VARCHAR",
        "updated_at": "TIMESTAMP"
    },
    "raw_departments": {
        "dept_name": "VARCHAR", "dept_head": "VARCHAR", "floor": "INT", "annual_budget": "DOUBLE"
    },
    "raw_students": {
        "student_id": "INT", "name": "VARCHAR", "major": "VARCHAR",
        "gpa": "DOUBLE", "credits": "INT", "year": "VARCHAR", "scholarship": "INT"
    },
    "stg_employees": {
        "emp_id": "INT", "name": "VARCHAR", "department": "VARCHAR",
        "role": "VARCHAR", "salary": "DOUBLE", "experience": "INT", "rating": "DOUBLE"
    },
    "stg_orders": {
        "order_id": "INT", "customer": "VARCHAR", "category": "VARCHAR",
        "item": "VARCHAR", "quantity": "INT", "unit_price": "DOUBLE",
        "total_amount": "DOUBLE", "status": "VARCHAR", "updated_at": "TIMESTAMP"
    },
    "stg_departments": {
        "dept_name": "VARCHAR", "dept_head": "VARCHAR", "floor": "INT", "annual_budget": "DOUBLE"
    },
    "dim_employees": {
        "emp_id": "INT", "name": "VARCHAR", "department": "VARCHAR", "role": "VARCHAR",
        "salary": "DOUBLE", "experience": "INT", "rating": "DOUBLE",
        "dept_head": "VARCHAR", "office_floor": "INT", "compensation_band": "VARCHAR"
    },
    "dim_departments": {
        "dept_name": "VARCHAR", "dept_head": "VARCHAR", "floor": "INT", "annual_budget": "DOUBLE",
        "employee_count": "BIGINT", "total_payroll": "DOUBLE", "avg_salary": "DOUBLE", "remaining_budget": "DOUBLE"
    },
    "fct_orders": {
        "order_id": "INT", "customer": "VARCHAR", "category": "VARCHAR", "item": "VARCHAR",
        "quantity": "INT", "unit_price": "DOUBLE", "total_amount": "DOUBLE",
        "status": "VARCHAR", "is_completed": "BOOLEAN", "updated_at": "TIMESTAMP"
    },
}


def _strip_dbt_jinja(sql_text: str) -> str:
    """Convert dbt Jinja blocks/refs/sources into plain DuckDB SQL for sqlglot.lineage."""
    sql_text = re.sub(r"\{\{\s*config\s*\(.*?\)\s*\}\}", "", sql_text, flags=re.DOTALL)
    sql_text = re.sub(r"\{%\s*if\s+is_incremental\s*\(\s*\)\s*%\}.*?\{%\s*endif\s*%\}", "", sql_text, flags=re.DOTALL)
    sql_text = re.sub(r"\{\{\s*source\s*\(\s*['\"][^'\"]+['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}", r"\1", sql_text)
    sql_text = re.sub(r"\{\{\s*ref\s*\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}", r"\1", sql_text)
    return sql_text.strip()


def _load_dbt_model_sql() -> Dict[str, str]:
    models: Dict[str, str] = {}
    for layer in ("silver", "gold"):
        layer_dir = os.path.join(DBT_MODELS_DIR, layer)
        if not os.path.isdir(layer_dir):
            continue
        for fname in os.listdir(layer_dir):
            if fname.endswith(".sql"):
                model_name = fname[:-4]
                with open(os.path.join(layer_dir, fname), "r", encoding="utf-8") as f:
                    models[model_name] = _strip_dbt_jinja(f.read())
    return models


def trace_query_lineage(
    query: str,
    extra_schemas: Optional[Dict[str, Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Use sqlglot.lineage to trace each output column back to its upstream source table columns."""
    schema = dict(WAREHOUSE_SCHEMAS)
    if extra_schemas:
        schema.update(extra_schemas)

    try:
        parsed = sqlglot.parse_one(query, read="duckdb")
    except Exception as e:
        return {"success": False, "error": f"SQL Parse Error: {str(e)}", "columns": []}

    select = parsed if isinstance(parsed, exp.Select) else parsed.find(exp.Select)
    if not select:
        return {"success": False, "error": "No SELECT statement found for lineage.", "columns": []}

    # Expand output column names (fallback to star expansion if SELECT *)
    output_cols: List[str] = []
    for sel in select.selects:
        if isinstance(sel, exp.Star):
            for tbl in parsed.find_all(exp.Table):
                if tbl.name in schema:
                    for col_name in schema[tbl.name].keys():
                        if col_name not in output_cols:
                            output_cols.append(col_name)
        else:
            col_alias = sel.alias_or_name
            if col_alias:
                output_cols.append(col_alias)

    column_lineages: List[Dict[str, Any]] = []
    for col in output_cols:
        sources: List[str] = []
        try:
            node = lineage(col, query, schema=schema, dialect="duckdb")
            for leaf in node.walk():
                if not leaf.downstream and isinstance(leaf.expression, exp.Table):
                    tbl_name = leaf.expression.name
                    col_name = leaf.name.split(".")[-1]
                    if tbl_name:
                        ref_str = f"{tbl_name}.{col_name}"
                        if ref_str not in sources:
                            sources.append(ref_str)
        except Exception:
            pass

        column_lineages.append({
            "output_column": col,
            "upstream_sources": sources,
        })

    return {
        "success": True,
        "columns": column_lineages,
    }


def get_warehouse_lineage() -> Dict[str, Any]:
    """Trace end-to-end Bronze -> Silver -> Gold column lineage across all dbt models."""
    models = _load_dbt_model_sql()
    silver_map: Dict[str, Dict[str, List[str]]] = {}

    # First pass: Bronze -> Silver
    for model_name, sql_text in models.items():
        if model_name.startswith("stg_"):
            res = trace_query_lineage(sql_text)
            col_map: Dict[str, List[str]] = {}
            for item in res.get("columns", []):
                col_map[item["output_column"]] = item["upstream_sources"]
            silver_map[model_name] = col_map

    # Second pass: Gold -> Silver -> Bronze
    gold_lineage: List[Dict[str, Any]] = []
    for model_name, sql_text in models.items():
        if model_name.startswith(("dim_", "fct_")):
            res = trace_query_lineage(sql_text)
            cols_info = []
            for item in res.get("columns", []):
                silver_refs = item["upstream_sources"]
                bronze_refs: List[str] = []
                for s_ref in silver_refs:
                    if "." in s_ref:
                        s_tbl, s_col = s_ref.split(".", 1)
                        upstream_b = silver_map.get(s_tbl, {}).get(s_col, [])
                        for b in upstream_b:
                            if b not in bronze_refs:
                                bronze_refs.append(b)
                cols_info.append({
                    "gold_column": item["output_column"],
                    "silver_sources": silver_refs,
                    "bronze_sources": bronze_refs,
                })
            gold_lineage.append({
                "model": model_name,
                "layer": "gold",
                "columns": cols_info,
            })

    return {
        "success": True,
        "models": gold_lineage,
        "silver_models": [
            {
                "model": m,
                "layer": "silver",
                "columns": [
                    {"silver_column": k, "bronze_sources": v}
                    for k, v in cols.items()
                ]
            }
            for m, cols in silver_map.items()
        ]
    }
