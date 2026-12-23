import { Component, inject } from '@angular/core';
import { forkJoin, of } from 'rxjs';
import { catchError } from 'rxjs/operators';
import { ApiService } from '../../../core/services/api.service';
import { AllocationResponse, DataRow } from '../../../core/models';
import { ControlNeed, TradeReportParams } from '../trade-report-controls/trade-report-controls.component';
import { TradeReportPageComponent } from '../trade-report-page/trade-report-page.component';

/**
 * Route: /trade-reports/period-pnl — port of js/trade-reports/period-pnl.js.
 * Realized PnL booked over [from_date, to_date] plus unrealized PnL as of
 * to_date, for one account+logic; by_symbol rows go through the data grid, while
 * period_pnl/symbol_count/squared_off_symbols feed the stats banner.
 * Backed by GET /api/data/trade-reports/period-pnl/{account}/{logic}/{from}/{to}/
 */
@Component({
  selector: 'app-period-pnl',
  standalone: true,
  imports: [TradeReportPageComponent],
  templateUrl: './period-pnl.component.html',
  styles: [':host { display: flex; flex: 1; min-height: 0; min-width: 0; }'],
})
export class PeriodPnlComponent {
  private api = inject(ApiService);

  needs: ControlNeed[] = ['account', 'logic', 'dates'];
  rows: DataRow[] = [];
  loading = false;
  error = '';
  controlsMessage = '';

  realizedPnl: number | null = null;
  unrealizedPnl: number | null = null;
  totalPnl: number | null = null;
  allocationAmount: number | null = null;
  symbolCount = 0;
  squaredOffCount = 0;

  onParams(p: TradeReportParams): void {
    if (!p.valid) {
      this.controlsMessage = p.message;
      this.rows = [];
      this.resetStats();
      return;
    }
    this.controlsMessage = '';
    this.loading = true;
    this.error = '';

    forkJoin({
      pnl: this.api.getPnlRange(p.accountId, p.logicId, p.fromDate, p.toDate),
      // Allocation is supplementary to this report (there's no
      // per-account+logic allocation endpoint) — reuse "by account" and
      // pick out this logic's row. Non-fatal if it fails.
      allocation: this.api
        .getAllocationByAccount(p.accountId)
        .pipe(catchError(() => of(null as AllocationResponse | null))),
    }).subscribe({
      next: ({ pnl: res, allocation }) => {
        this.loading = false;
        const bySymbol = res.by_symbol || [];
        const periodPnl = res.period_pnl || {};

        // Realized = booked during [from, to] inclusive; Unrealized = open
        // exposure as of `to`; Total = the two summed — all computed by the API.
        this.realizedPnl = periodPnl.realized_pnl ?? null;
        this.unrealizedPnl = periodPnl.unrealized_pnl ?? null;
        this.totalPnl = periodPnl.total_pnl ?? null;
        this.symbolCount = res.symbol_count ?? bySymbol.length;
        this.squaredOffCount = (res.squared_off_symbols || []).length;

        const allocRow = allocation?.rows.find((r) => String(r['logic_id']) === p.logicId);
        this.allocationAmount = allocRow ? Number(allocRow['allocation']) : null;

        this.rows = bySymbol;
      },
      error: (err) => {
        this.loading = false;
        this.rows = [];
        this.resetStats();
        this.error = err?.message || 'Failed to load period PnL.';
      },
    });
  }

  private resetStats(): void {
    this.realizedPnl = null;
    this.unrealizedPnl = null;
    this.totalPnl = null;
    this.allocationAmount = null;
    this.symbolCount = 0;
    this.squaredOffCount = 0;
  }

  fmtAllocation(val: number | null): string {
    if (val === null || isNaN(val)) return '—';
    return val.toLocaleString();
  }

  pnlClass(val: number | null): string {
    if (val === null) return '';
    if (val > 0) return 'color-positive';
    if (val < 0) return 'color-negative';
    return '';
  }

  fmtPnl(val: number | null): string {
    if (val === null) return '—';
    return (Math.round(val * 100) / 100).toLocaleString();
  }
}
