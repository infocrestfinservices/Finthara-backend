"""
real_estate_word_notes.py

The explanatory text printed UNDER each table of the Real Estate Word report: one short
paragraph on how to read the table and what it means for a lender, then bullet points on
the rows that matter, each with this project's own figure (the figure is added by
real_estate_word.py from the table itself). REAL ESTATE ONLY. Written by hand, not by AI;
nothing here states a number -- every number in a bullet comes from the table.

Agreed 27 Nov 2026: "har table ke neeche theory -- ek chhota paragraph aur kuchh related
points", in every Real Estate report (Residential, Commercial, mixed-use).
"""

from __future__ import annotations

import re

# ── how to read each year-wise table (keyed by statement table key) ───────────
TABLE_NOTES = {
    "re_sales": "How to read this table: the upper rows count the flats booked and the flats "
                "still unsold at each year end; the middle rows give the value of those "
                "bookings; the lower rows show the cash actually received under the payment "
                "plan — part at booking, part as construction progresses and the rest at "
                "possession. Bookings tell a lender how fast the flats are selling; "
                "collections tell the lender how much cash is really coming in to fund "
                "construction and repay the loan.",
    "re_cost": "How to read this table: each row is a cost head and each column the year in "
               "which that money is spent. Land is paid at the start; construction, design "
               "fees and contingency are spread over the construction months. The bottom row "
               "is the total cash the project needs for development in each year, which is "
               "what own money, the loan and buyers' payments together must cover.",
    "re_loan": "How to read this table: the opening loan plus the amount drawn, less the "
               "amount repaid, gives the closing loan for each year. Interest is paid in cash "
               "every month on the balance outstanding. The closing cash line sits alongside "
               "so a reader can see whether the project holds enough cash when the loan falls "
               "due.",
    "re_pnl": "How to read this table: revenue is recognised when the flats are handed over "
              "at possession (flats sold later, in the month they are sold), so the years "
              "before possession show little or no revenue. The cost of units sold is the "
              "development cost belonging to those flats; the difference is gross profit. "
              "Selling, brokerage, admin and salary costs give EBITDA, and interest and tax "
              "(worked out yearly, earlier losses set off) give the net profit.",
    "re_cash_flow": "How to read this table: it is in three blocks. OPERATING shows cash from "
                    "buyers less cash spent on land, construction, running costs and tax. "
                    "FINANCING shows money brought in by the promoter and the bank, the "
                    "loan and interest paid back, and any surplus paid out to the promoter "
                    "(only after the loan is repaid). POSITION adds the two to give the cash "
                    "balance at each year end.",
    "re_balance_sheet": "How to read this table: assets (cash, money due from buyers and the "
                        "cost of flats not yet handed over) must equal what is owed (the loan "
                        "and the advances received from buyers before possession) plus the "
                        "promoter's own money and the profit kept in the project after any "
                        "payouts. The two totals agree in every year.",
    "co_revenue": "How to read this table: occupancy shows how much of the building is let "
                  "on average in each year. Rent and the CAM charge recovered from tenants "
                  "make up revenue; running costs are taken off to give net operating income "
                  "(NOI), the cash the building itself produces each year.",
    "co_development": "How to read this table: base development spend is land, construction "
                      "and fees as they are paid. Interest on the loan during construction is "
                      "added to the cost (capitalised) because there is no rent yet to pay "
                      "it. The last two rows show how much of each year's spend came from "
                      "the loan and how much from the promoter.",
    "co_pnl": "How to read this table: NOI is rent less running costs. Depreciation spreads "
              "the building's cost over its life; interest is the cost of the loan once the "
              "building is operating. The gain on sale is the assumed sale of the building at "
              "the exit month — an estimate, not cash received during the operating years.",
    "co_cash_flow": "How to read this table: cash from operations is what the building earns "
                    "after running costs, interest and tax. Construction spend, the loan "
                    "drawn, principal repaid and the sale proceeds at exit are shown "
                    "separately so a reader can follow every rupee into and out of the "
                    "project.",
    "co_balance_sheet": "How to read this table: the property is shown at cost less "
                        "depreciation; against it stand the loan, the deposits held for "
                        "tenants (refundable, so a liability) and the owners' equity. The "
                        "balance check row must be zero in every year.",
    "co_loan_dscr": "How to read this table: DSCR (debt service coverage ratio) is net "
                    "operating income divided by the loan instalments due (interest plus "
                    "principal). A DSCR of 1.20x means the building earns ₹1.20 for every "
                    "₹1 the bank must be paid. It is counted only in operating years with "
                    "instalments due.",
    "mx_sales": "How to read this table: flat sales booked is the value of flats sold in the "
                "year; cash collected is what buyers actually paid under the payment plan; "
                "the balance still due is the money owed by buyers at year end. Commercial "
                "rent begins only once the building is complete and the space is let.",
    "mx_loan": "How to read this table: the loan is drawn as construction spend is incurred, "
               "up to the sanctioned amount. Interest is charged on the balance each month; "
               "principal is repaid in equal instalments after the moratorium. The last row "
               "is the loan still owed at each year end.",
    "mx_pnl": "How to read this table: flat revenue is recognised as construction "
              "progresses, not when the flat is booked; the cost of flats sold is matched to "
              "it. Rent is added, running costs, depreciation, interest and fees are taken "
              "off, and tax is worked out once a year after setting off earlier losses.",
    "mx_cash_flow": "How to read this table: net project cash flow is cash from buyers and "
                    "tenants less land, construction and running costs, before the loan and "
                    "tax. Tax and debt service are then taken off and the promoter's money "
                    "added to give the closing cash. Any shortfall is shown as a funding gap "
                    "rather than as negative cash.",
    "mx_balance_sheet": "How to read this table: assets are cash, money due from buyers, "
                        "flats still under construction and the commercial property; against "
                        "them stand advances from buyers, the bank loan and the promoter's "
                        "equity. The balance check row must be zero in every year.",
    "mx_bank": "How to read this table: cash available for debt service is the year's project "
               "cash flow after tax. Dividing it by interest plus principal due gives DSCR; "
               "EBIT divided by interest gives interest cover. Both are shown only in years "
               "in which principal is being repaid.",
    "re_scenario": "How to read this table: the base case is the plan; the upside assumes "
                   "higher selling prices and lower cost, the downside lower prices and "
                   "higher cost. Comparing operating profit and margin across the three shows "
                   "how much room the project has before it stops making money.",
    "summary": "How to read this table: these are the headline lines of the projection, one "
               "per row, taken from the detailed statements that follow. Revenue and profit "
               "show the earning power of the project; closing cash shows whether money "
               "builds up in the project or runs short.",
    "ratios": "How to read this table: each ratio is worked out from the statements in this "
              "report. Cover ratios above 1 mean the loan is paid out of earnings with "
              "something to spare; margins show how much of revenue is left as profit; debt "
              "to equity shows how much of the project the bank is financing compared with "
              "the promoter.",
}

# ── what each row means (first match wins; labels are matched from the start) ─
ROW_NOTES = [
    (r"ebitda margin|noi margin", "operating earnings as a share of revenue"),
    (r"net profit margin", "profit after tax as a share of revenue"),
    (r"construction spend", "money spent on building the project, including interest "
                            "added to the loan during construction"),
    (r"units sold", "flats booked in the year"),
    (r"units unsold", "flats not yet booked at the year end — stock still to be sold"),
    (r"gross booking value|flat sales booked", "the sale value of the flats booked in the year"),
    (r"other income", "extra charges such as parking, preferred location and amenities"),
    (r"total booking value", "everything buyers have agreed to pay for the flats booked in "
                             "the year"),
    (r"collected at booking", "the down-payment received when a flat is booked"),
    (r"collected during construction", "instalments received as construction stages are "
                                       "completed"),
    (r"collected at possession", "the balance received when the flat is handed over"),
    (r"total collections|cash collected from buyers|customer collections",
     "cash actually received from buyers in the year — the money that pays for construction"),
    (r"balance still due", "money buyers still owe at the year end under their agreements"),
    (r"land$", "the cost of the land, paid at the start of the project"),
    (r"construction$", "the building cost, spread over the construction months"),
    (r"approvals", "statutory approvals, permits and similar fees"),
    (r"design", "architects', engineers' and other professional fees"),
    (r"contingency", "a reserve for cost over-runs"),
    (r"total development cost|total development spend", "the full cost of building the project "
                                                        "in the year"),
    (r"base development spend", "land, construction and fees as they are paid"),
    (r"capitalised interest|interest added to the loan", "interest added to the loan instead of "
                                                         "being paid in cash"),
    (r"opening loan", "the loan owed at the start of the year"),
    (r"loan drawn", "money taken from the bank in the year"),
    (r"loan repaid from sale", "loan cleared out of the sale proceeds at exit"),
    (r"loan repaid|principal repaid", "loan principal paid back to the bank in the year"),
    (r"closing loan|loan outstanding|bank loan", "the loan still owed to the bank at the year end"),
    (r"interest paid in cash|interest paid", "interest paid to the bank in cash in the year"),
    (r"interest charged|interest expense|interest$", "the interest cost of the loan for the year"),
    (r"processing fee|loan processing fee", "the bank's one-time fee for sanctioning the loan"),
    (r"closing cash|cash & bank|cash$", "cash held by the project at the year end"),
    (r"revenue$|total revenue", "the income the model recognises in the year"),
    (r"flat revenue recognised", "flat sales recognised as income in step with construction "
                                 "progress"),
    (r"commercial rental income|gross rental income", "rent earned from the commercial space"),
    (r"cam", "maintenance charges recovered from tenants"),
    (r"cost of units sold|cost of flats sold", "the development cost belonging to the flats "
                                               "whose revenue is recognised"),
    (r"gross profit", "revenue less the cost of the flats sold"),
    (r"sales & marketing", "advertising and sales costs"),
    (r"brokerage", "commission paid to brokers on sales"),
    (r"admin", "office and administrative overheads"),
    (r"salaries", "salaries of the project and sales team"),
    (r"operating expenses", "the running costs of the project in the year"),
    (r"ebitda", "earnings before interest, tax and depreciation — what the project earns "
                "from its operations"),
    (r"ebit$", "earnings before interest and tax"),
    (r"net operating income", "rent and recoveries less running costs — the cash the "
                              "building produces"),
    (r"depreciation", "the building's cost spread over its useful life (not a cash cost)"),
    (r"gain on sale", "profit on the assumed sale of the building at the exit month"),
    (r"profit before tax", "profit after interest, before tax"),
    (r"tax paid|income tax paid", "tax paid in cash in the year"),
    (r"tax|income tax", "tax on the year's profit"),
    (r"net profit|profit after tax", "profit left after interest and tax"),
    (r"net operating cash flow|cash flow from operations", "cash the project's operations "
                                                           "generate after costs and tax"),
    (r"net project cash flow", "cash from buyers and tenants less land, construction and "
                               "running costs, before the loan and tax"),
    (r"equity brought in|own money", "money put in by the promoter"),
    (r"sponsor top-up", "extra money the promoter must add because cash would otherwise run "
                        "short"),
    (r"net financing cash flow", "the net money from the promoter and the bank after loan "
                                 "and interest payments"),
    (r"net cash flow for the year", "the change in the project's cash over the year"),
    (r"debt service|total debt service", "interest plus principal due to the bank in the year"),
    (r"cash flow available", "the year's project cash flow after tax — what is available to "
                             "pay the bank"),
    (r"net sale proceeds", "money received from the assumed sale of the building, after "
                           "selling costs"),
    (r"distribution", "cash paid out to the owners"),
    (r"receivables", "money due from buyers for work already completed"),
    (r"inventory|flats under construction", "the cost of flats built but not yet handed over"),
    (r"commercial property|net property", "the building at cost less depreciation"),
    (r"total assets", "everything the project owns at the year end"),
    (r"customer advances|advances from buyers", "money received from buyers ahead of the work "
                                                "it pays for"),
    (r"refundable security deposits", "deposits held for tenants, repayable when they leave"),
    (r"equity$", "the promoter's own money in the project"),
    (r"retained earnings", "profit kept in the project"),
    (r"total equity", "the promoter's money plus profit kept in the project"),
    (r"total liabilities", "everything owed plus the owners' share — equals total assets"),
    (r"balance check", "assets less liabilities and equity — must be zero"),
    (r"operating months", "months in the year in which the building is operating"),
    (r"average occupancy", "the average share of the space that is let in the year"),
    (r"dscr", "how many times the year's cash covers the loan instalments due"),
    (r"interest cover", "how many times earnings cover the interest due"),
    (r"ebitda margin|noi margin", "operating earnings as a share of revenue"),
    (r"net profit margin", "profit after tax as a share of revenue"),
    (r"debt to equity", "the loan compared with the promoter's equity"),
    (r"collections$", "cash received from buyers in the year"),
    (r"development cost$", "money spent on land and construction in the year"),
    (r"selling price change", "the change in selling prices tested in each case"),
    (r"development cost change", "the change in development cost tested in each case"),
    (r"total cost", "the total cost in each case"),
    (r"operating profit", "profit before interest and tax in each case"),
    (r"profit margin", "operating profit as a share of revenue in each case"),
]
_COMPILED = [(re.compile(r"^(?:" + pat + r")", re.I), text) for pat, text in ROW_NOTES]


def row_note(label: str):
    for rx, text in _COMPILED:
        if rx.search(str(label).strip()):
            return text
    return None


_POSITION = re.compile(r"closing|outstanding|at year end|still due|unsold|^cash( &|$)|"
                       r"total assets|^equity$|total equity|retained|receivables|inventory|"
                       r"advances|property|deposits|^bank loan|total liabilities|"
                       r"balance check|opening", re.I)
_RATIO = re.compile(r"dscr|cover|margin|occupancy|debt to equity|change", re.I)


def row_kind(label: str) -> str:
    low = str(label)
    if re.match(r"^units", low, re.I):
        return "count" if "unsold" not in low.lower() else "position"
    if _RATIO.search(low):
        return "ratio"
    if _POSITION.search(low):
        return "position"
    return "flow"


# ── notes for the other tables (paragraph, bullets) ───────────────────────────
SECTION_NOTES = {
    "headline": ("How to read this table: these are the figures a lender looks at first, all "
                 "taken from the recalculated model. Each one is explained in detail in the "
                 "section that covers it later in this report.",
                 [("Cost and funding", "what the project costs and how much of it the bank "
                   "is asked to fund."),
                  ("Profit and returns", "what the project earns after all costs, interest "
                   "and tax, and the yearly return on the money invested (IRR)."),
                  ("Loan safety", "the cover ratios show how comfortably the loan can be "
                   "repaid from the project's own cash.")]),
    "particulars": ("How to read this table: these are the plain facts of the project as the "
                    "promoter gave them. Where a detail was not given, the table says so "
                    "rather than filling it with a guess.",
                    [("Type of project", "decides which model is used: flats built to sell, "
                      "space built to lease, or both."),
                     ("Construction and model period", "construction months set when the "
                      "money is spent; the model follows the project month by month for 60 "
                      "months.")]),
    "cost_means": ("How to read this table: the upper block is what the project costs; the "
                   "lower block is where that money comes from. The two totals are equal, so "
                   "every rupee of cost has a source. The share column shows each line as a "
                   "part of the total cost.",
                   [("Own money", "the promoter's stake; a larger share gives the lender more "
                     "comfort."),
                    ("Bank loan", "the share the bank is asked to finance; banks usually want "
                     "it to stay well below the total cost."),
                    ("Buyers' payments", "in a project built to sell, instalments from buyers "
                     "pay for part of the construction — so sales speed matters to the "
                     "funding plan.")]),
    "units": ("How to read this table: each row is a flat type. Its sales value is units × "
              "size × base price; the share column shows how much of the total each type "
              "brings in. The model then raises prices each year by the stated escalation.",
              [("Concentration", "if one type brings in most of the value, the project "
                "depends heavily on demand for that type."),
               ("Base price", "the selling rate per sq ft before any yearly escalation.")]),
    "spaces": ("How to read this table: each row is a type of commercial space. Its annual "
               "rent is area × monthly rent × 12 × expected occupancy; the share column shows "
               "how much of the rent each type brings in.",
               [("Occupancy", "the share of the space expected to be let once the building "
                 "is full; empty space earns nothing."),
                ("Rent mix", "a building that depends on one kind of tenant carries more "
                 "risk than one with a spread.")]),
    "loan_cover": ("How to read this table: the loan is drawn once and repaid once from the "
                   "project's cash. Repayment cover compares the cash in hand just before "
                   "repayment with the amount to be repaid; interest cover compares earnings "
                   "with the interest paid; loan to cost shows how much of the project the "
                   "bank is financing.",
                   [("Repayment cover", "above 1.5x the loan is well covered; below 1.0x "
                     "the project cannot repay it from its own cash."),
                    ("Interest cover", "the higher it is, the more easily the interest is "
                     "met from earnings."),
                    ("Loan to cost", "a lower share means the promoter carries more of the "
                     "risk.")]),
    "lending_tests": ("How to read this table: each row is a test a lender applies. Actual is "
                      "the project's figure, Required is the bar, and Result says whether it "
                      "is met. One failed test is enough for the loan to need restructuring.",
                      [("PASS", "the project meets the bar."),
                       ("FAIL", "the project misses the bar; the loan or the funding plan "
                        "must change."),
                       ("REVIEW", "not a failure, but a point the lender will want "
                        "explained.")]),
    "checks": ("How to read this table: each check compares two figures that must agree — for "
               "example the balance sheet's two sides, or cash in the cash flow and on the "
               "balance sheet. They prove the model's arithmetic holds together, so the "
               "figures in this report can be relied on.", []),
    "assumptions": ("How to read this table: these are the inputs the whole model is built "
                    "on. Lines marked \"assumed\" were not given by the promoter; a standard "
                    "value was used and its source is shown. Changing any input changes the "
                    "figures in every table.",
                    [("Given by the promoter", "figures with no \"assumed\" mark come from "
                      "the promoter's own answers."),
                     ("Assumed", "standard values from the Assumption Sheet or a stated "
                      "Finthara default; worth confirming before the report is submitted.")]),
    "charts": ("How to read this table: each chart shows one part of the story told by the "
               "statements; the reading column gives the figure to take away from it.", []),
    "swot": ("How to read these tables: strengths and weaknesses come from the project's own "
             "figures and the bank verdict; opportunities and threats are general to a project "
             "of this kind. Any point that depends on the local market is marked “to be "
             "verified” and must be checked on the ground.",
             [("Strengths and weaknesses", "inside the project — its cost, funding, profit "
               "and loan cover."),
              ("Opportunities and threats", "outside the project — demand, prices, rents, "
               "competing supply and approvals.")]),
}
