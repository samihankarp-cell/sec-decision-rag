"""Sandbox rewriter prompts: v2 plus one outside suggestion each (2026-11-25).

Each variant changes ONE thing in v2, so its effect can be measured on its own.
The suggestions are general finance/search practice; none comes from looking
at FinanceBench questions.
  s1   expand a company nickname into nickname + full name (matched company only)
  s2   pair shorthand with line items AND co-occurring anchor terms
  s3   "retry-style": allowed to name the likely statement/section and use synonyms
       (meant for a second pass; tested here as a first pass to see its pull)
  s4   strip question words and filler from the query
  s124 s1 + s2 + s4 together
"""
from secrag.retrieve import REWRITE_PROMPT_V2 as V2

RULE1 = """1. Translate finance shorthand into the line items a filing uses, and keep the original term too.
   e.g. capex -> purchases of property, plant and equipment; revenue -> net sales, total revenues;
   EBITDA -> operating income, depreciation and amortization."""
RULE3 = """3. If the question itself names a financial statement (cash flow statement, balance sheet,
   income statement), include it. Do not add a statement, document type or section it doesn't name."""
RULE5 = "5. Drop instructions that don't help search (round to two decimals, answer in USD millions, explain why)."
RULE6 = """6. Never add facts, numbers or companies that are not in the question. Keep the question's own key
   words. 8 to 25 words."""

S1_RULE6 = """6. Never add facts, numbers or companies that are not in the question. Keep the question's own key
   words. If the question calls a company in the list by a nickname, ticker or shorthand, write both
   that shorthand and the company's full name from the list (e.g. JnJ -> JnJ Johnson & Johnson).
   Never add any other company. 8 to 30 words."""
S2_RULE1 = """1. Translate finance shorthand into the line items a filing uses, and keep the original term too,
   plus one or two terms that usually appear next to it in the same disclosure.
   e.g. capex -> purchases of property, plant and equipment, capital expenditures;
   free cash flow -> operating cash flow, capital expenditures, purchases of property, plant and equipment;
   revenue -> net sales, total revenues."""
S3_RULE3 = """3. Name the financial statement or filing section most likely to hold the answer (consolidated
   statements of income, consolidated balance sheets, consolidated statements of cash flows,
   Item 7 MD&A, notes to consolidated financial statements), and use alternative line-item names
   and synonyms rather than repeating the question's wording."""
S4_RULE5 = """5. Drop instructions that don't help search (round to two decimals, answer in USD millions, explain why)
   and drop question words and filler (what was, how much did, can you tell me, roughly). Keep nouns,
   line items, company names and periods."""


def _swap(text: str, old: str, new: str) -> str:
    assert old in text, "v2 prompt changed; update the variant rules"
    return text.replace(old, new)


VARIANTS = {
    "s1": _swap(V2, RULE6, S1_RULE6),
    "s2": _swap(V2, RULE1, S2_RULE1),
    "s3": _swap(V2, RULE3, S3_RULE3),
    "s4": _swap(V2, RULE5, S4_RULE5),
    "s124": _swap(_swap(_swap(V2, RULE6, S1_RULE6), RULE1, S2_RULE1), RULE5, S4_RULE5),
}
