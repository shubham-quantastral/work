import { Component, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApiService } from '../../../core/services/api.service';
import { DataRow } from '../../../core/models';
import { ControlNeed, TradeReportParams } from '../trade-report-controls/trade-report-controls.component';
import { TradeReportPageComponent } from '../trade-report-page/trade-report-page.component';

/**
 * Route: /trade-reports/allocation-by-logic — port of
 * js/trade-reports/allocation-by-logic.js. Current capital allocation for
 * one logic, one row per account. Only needs the Logic picker (`needs:
 * ['logic']`) — no account picker, no date range, since it always reads
 * *current* allocation.
 * Backed by GET /api/data/trade-reports/allocation/by-logic/{logic}/
 */
@Component({
  selector: 'app-allocation-by-logic',
  standalone: true,
  imports: [CommonModule, TradeReportPageComponent],
  templateUrl: './allocation-by-logic.component.html',
  styles: [':host { display: flex; flex: 1; min-height: 0; min-width: 0; }'],
})
export class AllocationByLogicComponent {
  private api = inject(ApiService);

  needs: ControlNeed[] = ['logic'];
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

    this.api.getAllocationByLogic(p.logicId).subscribe({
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
        this.error = err?.message || 'Failed to load allocation by logic.';
      },
    });
  }
}
