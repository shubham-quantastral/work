import { Component, inject } from '@angular/core';
import { ApiService } from '../../../core/services/api.service';
import { DataRow } from '../../../core/models';
import { ControlNeed, TradeReportParams } from '../trade-report-controls/trade-report-controls.component';
import { TradeReportPageComponent } from '../trade-report-page/trade-report-page.component';

/**
 * Route: /trade-reports/cash-holdings — cash (balance file's opening_balance
 * / available) and holding amount (sum of opening_quantity * close_price
 * from the holding file) on one date, for every Zerodha account holder.
 * Missing S3 files are flagged per client in the `remarks` column.
 * Backed by GET /api/data/trade-reports/cash-holdings/{date}/
 */
@Component({
  selector: 'app-cash-holdings',
  standalone: true,
  imports: [TradeReportPageComponent],
  templateUrl: './cash-holdings.component.html',
  styles: [':host { display: flex; flex: 1; min-height: 0; min-width: 0; }'],
})
export class CashHoldingsComponent {
  private api = inject(ApiService);

  needs: ControlNeed[] = ['date'];
  rows: DataRow[] = [];
  loading = false;
  error = '';
  controlsMessage = '';

  totalCash: number | null = null;
  totalHolding: number | null = null;
  clientCount = 0;
  missingBalance = 0;
  missingHolding = 0;

  onParams(p: TradeReportParams): void {
    if (!p.valid) {
      this.controlsMessage = p.message;
      this.rows = [];
      return;
    }
    this.controlsMessage = '';
    this.loading = true;
    this.error = '';

    this.api.getCashHoldings(p.date).subscribe({
      next: (res) => {
        this.loading = false;
        this.totalCash = res.total_cash;
        this.totalHolding = res.total_holding_amount;
        this.clientCount = res.client_count;
        this.missingBalance = res.missing_balance_files;
        this.missingHolding = res.missing_holding_files;

        const allMissing =
          res.client_count > 0 && res.missing_balance_files === res.client_count && res.missing_holding_files === res.client_count;
        if (allMissing) {
          this.rows = [];
          this.error = `Balance and holding files are not present for ${p.date}.`;
          return;
        }
        this.rows = (res.rows || []).map((r) => ({
          account_id: r['account_id'],
          account_holder_name: r['account_holder_name'],
          cash: r['cash'],
          holding_amount: r['holding_amount'],
          remarks: r['remarks'],
        }));
      },
      error: (err) => {
        this.loading = false;
        this.rows = [];
        this.error = err?.message || 'Failed to load cash & holdings.';
      },
    });
  }

  fmtAmount(val: number | null): string {
    if (val === null) return '—';
    return (Math.round(val * 100) / 100).toLocaleString();
  }
}
