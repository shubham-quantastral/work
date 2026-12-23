import { Component, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { DataRow, HoldingPeriodSummary } from '../../../core/models';
import { ControlNeed, TradeReportParams } from '../trade-report-controls/trade-report-controls.component';
import { TradeReportPageComponent } from '../trade-report-page/trade-report-page.component';

/**
 * Route: /trade-reports/holding-period — port of js/trade-reports/holding-period.js.
 * Same closed-trade ledger as Closed Trades, plus a stats banner computed
 * from the backend's `holding_period_summary`.
 * Backed by GET /api/data/trade-reports/holding-period/{account}/{logic}/{from}/{to}/
 */
@Component({
  selector: 'app-holding-period',
  standalone: true,
  imports: [TradeReportPageComponent],
  templateUrl: './holding-period.component.html',
  styles: [':host { display: flex; flex: 1; min-height: 0; min-width: 0; }'],
})
export class HoldingPeriodComponent {
  private api = inject(ApiService);

  needs: ControlNeed[] = ['account', 'logic', 'dates'];
  rows: DataRow[] = [];
  loading = false;
  error = '';
  controlsMessage = '';
  summary: HoldingPeriodSummary = {};

  onParams(p: TradeReportParams): void {
    if (!p.valid) {
      this.controlsMessage = p.message;
      this.rows = [];
      this.summary = {};
      return;
    }
    this.controlsMessage = '';
    this.loading = true;
    this.error = '';

    this.api.getHoldingPeriod(p.accountId, p.logicId, p.fromDate, p.toDate).subscribe({
      next: (res) => {
        this.loading = false;
        this.rows = res.closed_trades || [];
        this.summary = res.holding_period_summary || {};
      },
      error: (err) => {
        this.loading = false;
        this.rows = [];
        this.summary = {};
        this.error = err?.message || 'Failed to load avg holding period.';
      },
    });
  }
}
