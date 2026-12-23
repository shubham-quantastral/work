import { Routes } from '@angular/router';

/**
 * Each Trade Reports "tab" is its own lazily-loaded route + component —
 * mirrors the old js/trade-reports/{closed-trades,holding-period,
 * period-pnl,allocation-by-logic,allocation-by-account}.js self-registered
 * routes, but as real, bookmarkable Angular routes instead of an in-page
 * sidebar switch.
 */
export const TRADE_REPORTS_ROUTES: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'closed-trades' },
  {
    path: 'closed-trades',
    loadComponent: () => import('./closed-trades/closed-trades.component').then((m) => m.ClosedTradesComponent),
  },
  {
    path: 'holding-period',
    loadComponent: () => import('./holding-period/holding-period.component').then((m) => m.HoldingPeriodComponent),
  },
  {
    path: 'period-pnl',
    loadComponent: () => import('./period-pnl/period-pnl.component').then((m) => m.PeriodPnlComponent),
  },
  {
    path: 'allocation-by-logic',
    loadComponent: () =>
      import('./allocation-by-logic/allocation-by-logic.component').then((m) => m.AllocationByLogicComponent),
  },
  {
    path: 'allocation-by-account',
    loadComponent: () =>
      import('./allocation-by-account/allocation-by-account.component').then((m) => m.AllocationByAccountComponent),
  },
  {
    path: 'cash-holdings',
    loadComponent: () => import('./cash-holdings/cash-holdings.component').then((m) => m.CashHoldingsComponent),
  },
];
