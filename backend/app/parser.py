import sqlglot
from sqlglot import exp
from typing import Dict, List, Any, Optional, Tuple
from .models import AstInfo

FORBIDDEN_EXPRESSION_TYPES = (
    exp.Drop,
    exp.Delete,
    exp.Update,
    exp.Insert,
    exp.Create,
    exp.Alter,
    exp.Copy,
    exp.Command,
    exp.Merge,
    exp.TruncateTable,
    exp.Pragma,
    exp.Attach,
    exp.Detach,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
)

FORBIDDEN_FUNCTIONS = {
    "read_csv", "read_csv_auto", "read_parquet", "read_json", "read_json_auto",
    "read_text", "read_blob", "glob", "duckdb_secrets", "getenv", "current_setting",
    "copy_to", "install_extension", "load_extension",
}


def validate_read_only_sql(raw_query: str) -> exp.Select:
    """Enforce strict read-only SELECT/CTE guardrail and block mutating or file-I/O SQL."""
    cleaned = raw_query.strip()
    if not cleaned:
        raise ValueError("Empty SQL query.")

    try:
        statements = [s for s in sqlglot.parse(cleaned, read="duckdb") if s is not None]
    except Exception:
        try:
            statements = [s for s in sqlglot.parse(cleaned) if s is not None]
        except Exception as e:
            raise ValueError(f"SQL Syntax Error: {str(e)}")

    if len(statements) != 1:
        raise ValueError("Read-Only Guardrail: Multiple SQL statements are not allowed.")

    root = statements[0]
    if isinstance(root, FORBIDDEN_EXPRESSION_TYPES) or not isinstance(root, (exp.Select, exp.With, exp.Union, exp.Subquery)):
        raise ValueError(
            f"Read-Only Guardrail: Statement type '{type(root).__name__}' is blocked. Only SELECT queries are permitted."
        )

    for node in root.walk():
        if isinstance(node, FORBIDDEN_EXPRESSION_TYPES):
            raise ValueError(
                f"Read-Only Guardrail: Mutating or unsafe operation '{type(node).__name__}' is blocked."
            )
        if isinstance(node, exp.Anonymous):
            fn_name = (node.name or "").lower()
            if fn_name in FORBIDDEN_FUNCTIONS or fn_name.startswith("pragma_"):
                raise ValueError(
                    f"Read-Only Guardrail: Unsafe function '{fn_name}()' is blocked."
                )
        if isinstance(node, exp.Func):
            fn_name = (node.sql_name() or "").lower()
            if fn_name in FORBIDDEN_FUNCTIONS or fn_name.startswith("pragma_"):
                raise ValueError(
                    f"Read-Only Guardrail: Unsafe function '{fn_name}()' is blocked."
                )

    if isinstance(root, exp.Select):
        return root
    select = root.find(exp.Select)
    if not select:
        raise ValueError("Only SELECT queries are supported in the visualizer.")
    return select


class ParsedSql:
    def __init__(self, raw_query: str):
        self.raw_query = raw_query.strip()
        self.expression = validate_read_only_sql(self.raw_query)

        self.ctes: List[Tuple[str, str]] = []
        for cte in self.expression.find_all(exp.CTE):
            alias = cte.alias
            sql_str = cte.this.sql()
            if alias:
                self.ctes.append((alias, sql_str))

        self.ast_info = self._extract_ast_info()

    def _extract_ast_info(self) -> AstInfo:
        cte_names = [alias for alias, _ in self.ctes]
        has_cte = len(cte_names) > 0

        all_tables = [t.name for t in self.expression.find_all(exp.Table)]
        tables = [t for t in all_tables if t not in cte_names]
        
        has_where = self.expression.find(exp.Where) is not None
        has_group_by = self.expression.find(exp.Group) is not None
        has_having = self.expression.find(exp.Having) is not None
        has_distinct = self.expression.find(exp.Distinct) is not None
        has_order_by = self.expression.find(exp.Order) is not None
        has_limit = self.expression.find(exp.Limit) is not None

        aggregates = []
        for agg in self.expression.find_all(exp.AggFunc):
            aggregates.append(agg.sql())

        windows = []
        for win in self.expression.find_all(exp.Window):
            windows.append(win.sql())
        has_window = len(windows) > 0

        return AstInfo(
            tables=list(dict.fromkeys(tables)),
            has_where=has_where,
            has_group_by=has_group_by,
            has_having=has_having,
            has_window=has_window,
            has_distinct=has_distinct,
            has_order_by=has_order_by,
            has_limit=has_limit,
            has_cte=has_cte,
            cte_names=cte_names,
            aggregates_used=aggregates,
            window_funcs_used=windows
        )

    @property
    def from_clause(self) -> Optional[exp.From]:
        return self.expression.find(exp.From)

    @property
    def joins(self) -> List[exp.Join]:
        return list(self.expression.find_all(exp.Join))

    @property
    def where_clause(self) -> Optional[exp.Where]:
        return self.expression.find(exp.Where)

    @property
    def group_clause(self) -> Optional[exp.Group]:
        return self.expression.find(exp.Group)

    @property
    def having_clause(self) -> Optional[exp.Having]:
        return self.expression.find(exp.Having)

    @property
    def select_expressions(self) -> List[exp.Expression]:
        return self.expression.selects

    @property
    def distinct(self) -> Optional[exp.Distinct]:
        return self.expression.find(exp.Distinct)

    @property
    def order_clause(self) -> Optional[exp.Order]:
        return self.expression.find(exp.Order)

    @property
    def limit_clause(self) -> Optional[exp.Limit]:
        return self.expression.find(exp.Limit)

    @property
    def offset_clause(self) -> Optional[exp.Offset]:
        return self.expression.find(exp.Offset)
