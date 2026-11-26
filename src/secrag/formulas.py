"""The writer never does arithmetic. It picks a tool and names its inputs;
plain Python computes the result. (Term: tool use, program-aided reasoning.)

Two kinds of tool:
1. A formula library of standard finance ratios with FIXED definitions, so
   the model can't drift to a wrong definition. Source: the standard ratio
   definitions in the CFA Program curriculum, "Financial Analysis Techniques"
   (activity, liquidity, solvency and profitability ratios). The list was
   written from that reference, never from the FinanceBench questions.
2. `calculator`: a general formula for anything the library doesn't cover,
   or when the question gives its own definition (the question wins).
   It parses with `ast` and allows only numbers, named inputs, + - * /,
   brackets, unary minus and round(). It never calls eval().
"""
import ast
import operator
from dataclasses import dataclass
from typing import Callable

DAYS_IN_YEAR = 365


class ToolError(ValueError):
    """Bad tool name, missing input, unknown name or divide by zero."""


def _div(a: float, b: float) -> float:
    if b == 0:
        raise ToolError("divide by zero")
    return a / b


@dataclass(frozen=True)
class Formula:
    name: str
    params: tuple[str, ...]
    fn: Callable[..., float]
    unit: str          # "%", "x" (times), "days", or "same" (same unit as inputs)
    definition: str    # plain words, shown to the writer


def _f(name, params, fn, unit, definition):
    return Formula(name, tuple(params.split()), fn, unit, definition)


LIBRARY: dict[str, Formula] = {f.name: f for f in [
    # profitability
    _f("gross_margin", "revenue cost_of_goods_sold",
       lambda revenue, cost_of_goods_sold: _div(revenue - cost_of_goods_sold, revenue) * 100,
       "%", "(revenue - cost of goods sold) / revenue"),
    _f("operating_margin", "operating_income revenue",
       lambda operating_income, revenue: _div(operating_income, revenue) * 100,
       "%", "operating income / revenue"),
    _f("net_margin", "net_income revenue",
       lambda net_income, revenue: _div(net_income, revenue) * 100,
       "%", "net income / revenue"),
    _f("ebitda", "operating_income depreciation_and_amortization",
       lambda operating_income, depreciation_and_amortization: operating_income + depreciation_and_amortization,
       "same", "operating income + depreciation and amortization"),
    _f("ebitda_margin", "operating_income depreciation_and_amortization revenue",
       lambda operating_income, depreciation_and_amortization, revenue:
       _div(operating_income + depreciation_and_amortization, revenue) * 100,
       "%", "(operating income + depreciation and amortization) / revenue"),
    _f("return_on_assets", "net_income average_total_assets",
       lambda net_income, average_total_assets: _div(net_income, average_total_assets) * 100,
       "%", "net income / average total assets"),
    _f("return_on_equity", "net_income average_shareholders_equity",
       lambda net_income, average_shareholders_equity: _div(net_income, average_shareholders_equity) * 100,
       "%", "net income / average shareholders' equity"),
    _f("effective_tax_rate", "income_tax_expense pretax_income",
       lambda income_tax_expense, pretax_income: _div(income_tax_expense, pretax_income) * 100,
       "%", "income tax expense / income before taxes"),
    _f("dividend_payout_ratio", "dividends net_income",
       lambda dividends, net_income: _div(dividends, net_income) * 100,
       "%", "dividends / net income"),
    # growth
    _f("percent_change", "old new",
       lambda old, new: _div(new - old, abs(old)) * 100,
       "%", "(new - old) / |old|"),
    _f("cagr", "start end years",
       lambda start, end, years: (_div(end, start) ** _div(1, years) - 1) * 100,
       "%", "(end / start)^(1 / years) - 1"),
    _f("average", "a b", lambda a, b: (a + b) / 2,
       "same", "(a + b) / 2, e.g. average of opening and closing balance"),
    # liquidity
    _f("current_ratio", "current_assets current_liabilities",
       lambda current_assets, current_liabilities: _div(current_assets, current_liabilities),
       "x", "current assets / current liabilities"),
    _f("quick_ratio", "cash short_term_investments receivables current_liabilities",
       lambda cash, short_term_investments, receivables, current_liabilities:
       _div(cash + short_term_investments + receivables, current_liabilities),
       "x", "(cash + short-term marketable investments + receivables) / current liabilities"),
    _f("cash_ratio", "cash short_term_investments current_liabilities",
       lambda cash, short_term_investments, current_liabilities:
       _div(cash + short_term_investments, current_liabilities),
       "x", "(cash + short-term marketable investments) / current liabilities"),
    _f("working_capital", "current_assets current_liabilities",
       lambda current_assets, current_liabilities: current_assets - current_liabilities,
       "same", "current assets - current liabilities"),
    # solvency
    _f("debt_to_equity", "total_debt total_shareholders_equity",
       lambda total_debt, total_shareholders_equity: _div(total_debt, total_shareholders_equity),
       "x", "total debt / total shareholders' equity"),
    _f("debt_to_assets", "total_debt total_assets",
       lambda total_debt, total_assets: _div(total_debt, total_assets),
       "x", "total debt / total assets"),
    _f("interest_coverage", "ebit interest_expense",
       lambda ebit, interest_expense: _div(ebit, interest_expense),
       "x", "EBIT / interest expense"),
    # activity
    _f("asset_turnover", "revenue average_total_assets",
       lambda revenue, average_total_assets: _div(revenue, average_total_assets),
       "x", "revenue / average total assets"),
    _f("fixed_asset_turnover", "revenue average_net_ppe",
       lambda revenue, average_net_ppe: _div(revenue, average_net_ppe),
       "x", "revenue / average net property, plant and equipment"),
    _f("inventory_turnover", "cost_of_goods_sold average_inventory",
       lambda cost_of_goods_sold, average_inventory: _div(cost_of_goods_sold, average_inventory),
       "x", "cost of goods sold / average inventory"),
    _f("days_inventory_on_hand", "cost_of_goods_sold average_inventory",
       lambda cost_of_goods_sold, average_inventory: _div(DAYS_IN_YEAR * average_inventory, cost_of_goods_sold),
       "days", "365 / inventory turnover"),
    _f("receivables_turnover", "revenue average_receivables",
       lambda revenue, average_receivables: _div(revenue, average_receivables),
       "x", "revenue / average receivables"),
    _f("days_sales_outstanding", "revenue average_receivables",
       lambda revenue, average_receivables: _div(DAYS_IN_YEAR * average_receivables, revenue),
       "days", "365 / receivables turnover"),
    _f("payables_turnover", "purchases average_payables",
       lambda purchases, average_payables: _div(purchases, average_payables),
       "x", "purchases / average trade payables (COGS is a common stand-in for purchases)"),
    _f("days_payables_outstanding", "purchases average_payables",
       lambda purchases, average_payables: _div(DAYS_IN_YEAR * average_payables, purchases),
       "days", "365 / payables turnover"),
    # cash flow
    _f("free_cash_flow", "operating_cash_flow capital_expenditures",
       lambda operating_cash_flow, capital_expenditures: operating_cash_flow - abs(capital_expenditures),
       "same", "cash from operations - capital expenditures"),
]}


# --------------------------------------------------------------------------
# General calculator
# --------------------------------------------------------------------------
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: _div}


def calculator(formula: str, values: dict[str, float]) -> float:
    """Evaluate e.g. "capex / revenue * 100" with named values. Anything other
    than numbers, known names, + - * /, brackets, unary minus, round(x, n)
    and average(x, y, ...) is refused, so a model can't run code through this."""
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as e:
        raise ToolError(f"cannot parse formula: {formula!r}") from e

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise ToolError(f"unknown name {node.id!r}; known: {sorted(values)}")
            return float(values[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            return _BIN[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "round"
                and not node.keywords and 1 <= len(node.args) <= 2):
            args = [ev(a) for a in node.args]
            return round(args[0], int(args[1])) if len(args) == 2 else round(args[0])
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "average"
                and not node.keywords and node.args):          # writer habit seen on dev, 2026-11-26
            args = [ev(a) for a in node.args]
            return sum(args) / len(args)
        raise ToolError(f"not allowed in a formula: {ast.dump(node)[:60]}")

    return ev(tree)


@dataclass
class ToolResult:
    tool: str
    inputs: dict[str, float]
    formula: str
    value: float
    unit: str


def run_tool(tool: str, inputs: dict[str, float], formula: str | None = None,
             unit: str | None = None) -> ToolResult:
    """Structured inputs (user's design, 2026-11-25): the writer puts each
    NUMBER straight into the tool's named input, so there are no separate
    number names to mismatch. tool = a library name or "calculator".
    For "calculator", the input names are the variables in `formula`, and
    `unit` is the unit the writer declares for the result."""
    if tool == "calculator":
        if not formula:
            raise ToolError("calculator needs a formula")
        return ToolResult(tool, dict(inputs), formula, calculator(formula, inputs), unit or "")
    f = LIBRARY.get(tool)
    if f is None:
        raise ToolError(f"unknown tool {tool!r}; use one from the library or 'calculator'")
    missing = [p for p in f.params if p not in inputs]
    extra = [p for p in inputs if p not in f.params]
    if missing or extra:
        msg = f"{tool} takes exactly {list(f.params)}"
        if missing:
            msg += f"; missing {missing}"
        if extra:
            msg += f"; {extra} is not an input of {tool}"
        raise ToolError(msg)
    vals = {p: float(inputs[p]) for p in f.params}
    return ToolResult(tool, vals, f.definition, float(f.fn(**vals)), f.unit)


def library_menu() -> str:
    """The list the writer sees in its prompt."""
    return "\n".join(f"- {f.name}({', '.join(f.params)}): {f.definition} [{f.unit}]"
                     for f in LIBRARY.values())
