import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.parser import ParsedSql, validate_read_only_sql
from app.quality import validate_table_in_con
from app.lineage import get_warehouse_lineage
import app.warehouse as wh


def test_quality_catches_duplicate_pks():
    con = duckdb.connect(":memory:")
    df = pd.DataFrame([
        {"emp_id": 1, "name": "Alice", "department": "Eng", "role": "Dev", "salary": 90000, "experience": 5, "rating": 4.8},
        {"emp_id": 1, "name": "Alice Dup", "department": "Eng", "role": "Dev", "salary": 90000, "experience": 5, "rating": 4.8},
    ])
    con.register("raw_employees", df)
    res = validate_table_in_con(con, "raw_employees")
    assert res["status"] == "FAIL"
    assert res["duplicate_keys"] == 1


def test_quality_catches_null_spike_and_row_drop():
    con = duckdb.connect(":memory:")
    df = pd.DataFrame([
        {"emp_id": 1, "name": None, "department": None, "role": "Dev", "salary": 90000, "experience": 5, "rating": 4.8},
        {"emp_id": 2, "name": None, "department": None, "role": "Dev", "salary": 80000, "experience": 4, "rating": 4.5},
    ])
    con.register("raw_employees", df)
    # 100% nulls in name/department + >20% drop from prev_row_count=10
    res = validate_table_in_con(con, "raw_employees", prev_row_count=10)
    assert res["status"] == "FAIL"
    check_names = {c["check"]: c["status"] for c in res["checks"]}
    assert check_names.get("row_count_anomaly") == "FAIL"
    assert check_names.get("null_ratio") == "WARN"


def test_quality_gate_blocks_gold_promotion(tmp_path, monkeypatch):
    temp_db = str(tmp_path / "test_wh_block.duckdb")
    monkeypatch.setattr(wh, "WAREHOUSE_PATH", temp_db)

    wh.seed_bronze_tables()
    # Inject duplicate order_id into raw_orders
    con = duckdb.connect(temp_db)
    con.execute(
        "INSERT INTO raw_orders VALUES (501, 'Dup Corp', 'Electronics', 'Monitor', 1, 100.0, 'Pending', '2026-01-02 00:00:00')"
    )
    con.close()

    result = wh.run_elt_pipeline(trigger_type="test", seed_bronze=False)
    assert result["success"] is False
    assert result["status"] == "BLOCKED_BY_QUALITY_GATE"
    assert result["models_built"] == 0

    con_check = duckdb.connect(temp_db)
    tbls = {r[0] for r in con_check.execute("SHOW TABLES").fetchall()}
    con_check.close()
    assert "fct_orders" not in tbls


def test_incremental_pipeline_idempotent(tmp_path, monkeypatch):
    temp_db = str(tmp_path / "test_wh_idem.duckdb")
    monkeypatch.setattr(wh, "WAREHOUSE_PATH", temp_db)

    # First run: initial load
    run1 = wh.run_elt_pipeline(trigger_type="test")
    assert run1["success"] is True
    assert run1["rows_inserted"] == 10
    assert run1["rows_updated"] == 0

    # Second run on exact same batch: 0 inserted, 0 updated, 10 skipped
    run2 = wh.run_elt_pipeline(trigger_type="test")
    assert run2["success"] is True
    assert run2["rows_inserted"] == 0
    assert run2["rows_updated"] == 0
    assert run2["rows_skipped"] == 10

    con = duckdb.connect(temp_db)
    cnt = con.execute("SELECT COUNT(*) FROM fct_orders").fetchone()[0]
    con.close()
    assert cnt == 10


def test_incremental_cdc_upsert_new_and_updated_rows(tmp_path, monkeypatch):
    temp_db = str(tmp_path / "test_wh_cdc.duckdb")
    monkeypatch.setattr(wh, "WAREHOUSE_PATH", temp_db)

    wh.run_elt_pipeline(trigger_type="test")

    # Simulate CDC batch: update order 503 + insert new order 511 with newer watermark
    con = duckdb.connect(temp_db)
    con.execute("UPDATE raw_orders SET status = 'Completed', updated_at = '2026-02-01 12:00:00' WHERE order_id = 503")
    con.execute("INSERT INTO raw_orders VALUES (511, 'Stark Ind', 'Electronics', 'AI Server', 2, 1500.0, 'Completed', '2026-02-01 12:05:00')")
    con.close()

    run2 = wh.run_elt_pipeline(trigger_type="test", seed_bronze=False)
    assert run2["success"] is True
    assert run2["rows_inserted"] == 1
    assert run2["rows_updated"] == 1
    assert run2["rows_skipped"] == 9

    con = duckdb.connect(temp_db)
    total_cnt = con.execute("SELECT COUNT(*) FROM fct_orders").fetchone()[0]
    updated_status = con.execute("SELECT status FROM fct_orders WHERE order_id = 503").fetchone()[0]
    con.close()
    assert total_cnt == 11
    assert updated_status == "COMPLETED"


@pytest.mark.parametrize("unsafe_sql", [
    "DROP TABLE employees",
    "DELETE FROM employees WHERE emp_id = 101",
    "UPDATE employees SET salary = 0",
    "INSERT INTO employees VALUES (999, 'Hacker', 'Eng', 'X', 0, 0, 0)",
    "COPY employees TO 'leak.parquet' (FORMAT PARQUET)",
    "SELECT * FROM read_csv('secrets.csv')",
    "SELECT * FROM read_parquet('secret.parquet')",
    "SELECT * FROM employees; DROP TABLE employees",
])
def test_read_only_guardrail_blocks_mutating_sql(unsafe_sql):
    with pytest.raises(ValueError, match="Read-Only Guardrail"):
        validate_read_only_sql(unsafe_sql)


def test_read_only_guardrail_allows_cte_and_select():
    q = "WITH high_sal AS (SELECT emp_id, salary FROM employees WHERE salary > 70000) SELECT * FROM high_sal"
    parsed = ParsedSql(q)
    assert parsed.ast_info.has_cte is True
    assert parsed.ast_info.cte_names == ["high_sal"]


def test_physical_query_profiler_and_guardrail_api():
    client = TestClient(app)
    res = client.post("/api/profile", json={"query": "SELECT * FROM employees WHERE salary > 70000"})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["execution_time_ms"] >= 0
    assert data["rows_scanned"] >= data["rows_returned"]
    assert len(data["operators"]) >= 1

    blocked = client.post("/api/profile", json={"query": "DROP TABLE employees"})
    assert blocked.status_code == 400


def test_lineage_traces_gold_to_bronze():
    res = get_warehouse_lineage()
    assert res["success"] is True
    models = {m["model"]: m for m in res["models"]}
    assert "fct_orders" in models
    col_map = {c["gold_column"]: c for c in models["fct_orders"]["columns"]}
    assert "raw_orders.unit_price" in col_map["total_amount"]["bronze_sources"]
