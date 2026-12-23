from django.urls import path

from .allocation import AccountAllocationView, LogicAllocationView
from .cash_holdings import CashHoldingsView
from .closed_trades import AccountLogicClosedTradesView
from .holding_period import AccountLogicHoldingPeriodView
from .options import AccountPnlOptionsView
from .period_pnl import AccountLogicPnlRangeView

urlpatterns = [
    # Dropdown options — must come before nothing in particular, but kept
    # first since every report tab loads it first.
    path("options/", AccountPnlOptionsView.as_view(), name="trade_report_options"),
    path(
        "closed-trades/<str:account_id>/<str:logic_id>/<str:from_date>/<str:to_date>/",
        AccountLogicClosedTradesView.as_view(),
        name="trade_report_closed_trades",
    ),
    path(
        "holding-period/<str:account_id>/<str:logic_id>/<str:from_date>/<str:to_date>/",
        AccountLogicHoldingPeriodView.as_view(),
        name="trade_report_holding_period",
    ),
    path(
        "period-pnl/<str:account_id>/<str:logic_id>/<str:from_date>/<str:to_date>/",
        AccountLogicPnlRangeView.as_view(),
        name="trade_report_period_pnl",
    ),
    # Allocation — current capital allocation, from
    # s3://<bucket>/trading/allocation/{logic}/current_allocation.csv
    path(
        "allocation/by-logic/<str:logic_id>/",
        LogicAllocationView.as_view(),
        name="trade_report_allocation_by_logic",
    ),
    path(
        "allocation/by-account/<str:account_id>/",
        AccountAllocationView.as_view(),
        name="trade_report_allocation_by_account",
    ),
    # Cash & Holdings — every Zerodha client's cash + holdings value on a date
    path("cash-holdings/<str:date>/", CashHoldingsView.as_view(), name="trade_report_cash_holdings"),
]
