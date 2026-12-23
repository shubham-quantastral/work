import { Component, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApiService } from '../../../core/services/api.service';
import { DataRow } from '../../../core/models';
import { ControlNeed, TradeReportParams } from '../trade-report-controls/trade-report-controls.component';
import { TradeReportPageComponent } from '../trade-report-page/trade-report-page.component';

/**
 * Route: /trade-reports/allocation-by-account — port of
 * js/trade-reports/allocation-by-account.js. Current capital allocation
 * for one account, one row per logic mapped to it. Only needs the Account
 * picker (`needs: ['account']`).
 * Backed by GET /api/data/trade-reports/allocation/by-account/{account}/
 */
@Component({
  selector: 'app-allocation-by-account',
  standalone: true,
  imports: [CommonModule, TradeReportPageComponent],
  templateUrl: './allocation-by-account.component.html',
  styles: [':host { display: flex; flex: 1; min-height: 0; min-width: 0; }'],
})
export class AllocationByAccountComponent {
  private api = inject(ApiService);

  needs: ControlNeed[] = ['account'];
  rows: DataRow[] = [];
  loading = false;
  error = '';
  controlsMessage = '';

  totalAllocation = 0;
  rowCount = 0;
  asOfDate = '—';

  onParams(p: TradeReportParams): void {
    if (!p.valid) {
      this.controlsMessage = p.message;
      this.rows = [];
      return;
    }
    this.controlsMessage = '';
    this.loading = true;
    this.error = '';

    this.api.getAllocationByAccount(p.accountId).subscribe({
      next: (res) => {
        this.loading = false;
        this.rows = res.rows || [];
        this.totalAllocation = res.total_allocation ?? 0;
        this.rowCount = this.rows.length;
        this.asOfDate = res.as_of_date || '—';
      },
      error: (err) => {
        this.loading = false;
        this.rows = [];
        this.error = err?.message || 'Failed to load allocation by account.';
      },
    });
  }
}
