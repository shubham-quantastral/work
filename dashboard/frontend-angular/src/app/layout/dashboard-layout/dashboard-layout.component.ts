import { Component, OnInit, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { AuthService } from '../../core/services/auth.service';
import { ToastService } from '../../core/services/toast.service';
import { SettingsModalComponent } from '../../shared/components/settings-modal/settings-modal.component';

interface NavLink {
  path: string;
  label: string;
}

/**
 * Shell rendered for every authenticated route: sidebar (Trade Reports
 * accordion + admin links + user profile/logout) and a `<router-outlet>`
 * for the active page. Replaces the sidebar/topbar markup that used to
 * live directly in dashboard.html — per-report toolbars (date pickers,
 * filters, plot, CSV) now live inside each trade-report page instead of
 * here, since each is its own route.
 */
@Component({
  selector: 'app-dashboard-layout',
  standalone: true,
  imports: [CommonModule, RouterLink, RouterLinkActive, RouterOutlet, SettingsModalComponent],
  templateUrl: './dashboard-layout.component.html',
  styleUrl: './dashboard-layout.component.css',
})
export class DashboardLayoutComponent implements OnInit {
  private auth = inject(AuthService);
  private toast = inject(ToastService);

  readonly profile = this.auth.profile;
  readonly tradeReportsExpanded = signal(true);
  readonly settingsOpen = signal(false);

  // Mirrors js/trade-reports/{closed-trades,holding-period,period-pnl,
  // allocation-by-logic,allocation-by-account}.js `registerRoute()` labels.
  // All five ride on the same 'pnl_account_wise' permission (see
  // accounts/permissions.py HasAccountPnlAccess on the backend).
  readonly tradeReportLinks: NavLink[] = [
    { path: '/trade-reports/closed-trades', label: 'Closed Trades' },
    { path: '/trade-reports/holding-period', label: 'Avg Holding Period' },
    { path: '/trade-reports/period-pnl', label: 'Period PnL' },
    { path: '/trade-reports/allocation-by-logic', label: 'Allocation by Logic' },
    { path: '/trade-reports/allocation-by-account', label: 'Allocation by Account' },
    { path: '/trade-reports/cash-holdings', label: 'Cash & Holdings' },
  ];

  ngOnInit(): void {
    this.auth.loadProfile().subscribe({
      error: () => {
        this.toast.error('Failed to load user profile. Check backend connection.');
        this.auth.logout();
      },
    });
  }

  get showTradeReports(): boolean {
    return !!this.profile()?.features?.includes('pnl_account_wise');
  }

  toggleTradeReports(): void {
    this.tradeReportsExpanded.update((v) => !v);
  }

  logout(): void {
    this.auth.logout();
  }
}
