import { Routes } from '@angular/router';
import { authGuard } from './core/guards/auth.guard';
import { adminGuard } from './core/guards/admin.guard';

/**
 * Top-level routing. Each "tab" the old dashboard.html rendered as a
 * sidebar item + a JS-driven view swap is now its own route:
 *   /login
 *   /trade-reports/closed-trades
 *   /trade-reports/holding-period
 *   /trade-reports/period-pnl
 *   /trade-reports/allocation-by-logic
 *   /trade-reports/allocation-by-account
 *   /account-holders   (admin only)
 *   /logics            (admin only)
 */
export const routes: Routes = [
  {
    path: 'login',
    loadComponent: () => import('./features/auth/login/login.component').then((m) => m.LoginComponent),
  },
  {
    path: '',
    loadComponent: () =>
      import('./layout/dashboard-layout/dashboard-layout.component').then((m) => m.DashboardLayoutComponent),
    canActivate: [authGuard],
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'trade-reports' },
      {
        path: 'trade-reports',
        loadChildren: () => import('./features/trade-reports/trade-reports.routes').then((m) => m.TRADE_REPORTS_ROUTES),
      },
      {
        path: 'account-holders',
        canActivate: [adminGuard],
        loadComponent: () =>
          import('./features/account-holders/account-holders.component').then((m) => m.AccountHoldersComponent),
      },
      {
        path: 'logics',
        canActivate: [adminGuard],
        loadComponent: () => import('./features/logics/logics.component').then((m) => m.LogicsComponent),
      },
    ],
  },
  { path: '**', redirectTo: 'login' },
];
