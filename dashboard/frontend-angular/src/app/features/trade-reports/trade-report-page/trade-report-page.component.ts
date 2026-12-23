import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { DataRow } from '../../../core/models';
import { DataGridComponent } from '../../../shared/components/data-grid/data-grid.component';
import {
  ControlNeed,
  TradeReportControlsComponent,
  TradeReportParams,
} from '../trade-report-controls/trade-report-controls.component';

/**
 * Shared page shell for every Trade Reports route: title + the
 * account/logic/date controls + (optional, via content projection) a
 * report-specific stats banner + the data grid / loading / error states.
 * Each concrete report component (ClosedTradesComponent, HoldingPeriod…)
 * owns its own fetch call and just feeds this shell `rows`/`loading`/
 * `error`, keeping the reports themselves tiny and independently routable.
 */
@Component({
  selector: 'app-trade-report-page',
  standalone: true,
  imports: [CommonModule, TradeReportControlsComponent, DataGridComponent],
  templateUrl: './trade-report-page.component.html',
  styleUrl: './trade-report-page.component.css',
})
export class TradeReportPageComponent {
  @Input() title = '';
  @Input() needs: ControlNeed[] = ['account', 'logic', 'dates'];
  @Input() featureKey = '';
  @Input() emptyMessage = 'No records found.';

  @Input() rows: DataRow[] = [];
  @Input() loading = false;
  @Input() error = '';
  @Input() controlsMessage = '';

  @Output() paramsChange = new EventEmitter<TradeReportParams>();
}
