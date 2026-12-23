import { Component, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { DataRow } from '../../../core/models';
import { ControlNeed, TradeReportParams } from '../trade-report-controls/trade-report-controls.component';
import { TradeReportPageComponent } from '../trade-report-page/trade-report-page.component';

/**
 * Route: /trade-reports/closed-trades — port of js/trade-reports/closed-trades.js.
 * Backed by GET /api/data/trade-reports/closed-trades/{account}/{logic}/{from}/{to}/
 */
@Component({
  selector: 'app-closed-trades',
  standalone: true,
  imports: [TradeReportPageComponent],
  template: `
    <app-trade-report-page
      title="Closed Trades"
      featureKey="closed_trades"
      [needs]="needs"
      emptyMessage="No closed trades found for this account/logic/date range."
      [rows]="rows"
      [loading]="loading"
      [error]="error"
      [controlsMessage]="controlsMessage"
      (paramsChange)="onParams($event)">
    </app-trade-report-page>
  `,
  styles: [':host { display: flex; flex: 1; min-height: 0; min-width: 0; }'],
})
export class ClosedTradesComponent {
  private api = inject(ApiService);

  needs: ControlNeed[] = ['account', 'logic', 'dates'];
  rows: DataRow[] = [];
  loading = false;
  error = '';
  controlsMessage = '';

  onParams(p: TradeReportParams): void {
    if (!p.valid) {
      this.controlsMessage = p.message;
      this.rows = [];
      return;
    }
    this.controlsMessage = '';
    this.loading = true;
    this.error = '';

    this.api.getClosedTrades(p.accountId, p.logicId, p.fromDate, p.toDate).subscribe({
      next: (res) => {
        this.loading = false;
        this.rows = res.closed_trades || [];
      },
      error: (err) => {
        this.loading = false;
        this.rows = [];
        this.error = err?.message || 'Failed to load closed trades.';
      },
    });
  }
}
