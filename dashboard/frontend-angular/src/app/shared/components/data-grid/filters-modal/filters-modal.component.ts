import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { FilterConfig, FilterRule, MetricRule, emptyFilterConfig } from '../grid.models';
import { HumanizePipe } from '../../../pipes/humanize.pipe';

/**
 * "Data Filters & Grouping" modal — port of the #filters-modal markup and
 * its handlers (renderFiltersModalUI / applyFilters / applyPreset / …) from
 * the old js/app.js.
 */
@Component({
  selector: 'app-filters-modal',
  standalone: true,
  imports: [CommonModule, FormsModule, HumanizePipe],
  templateUrl: './filters-modal.component.html',
  styleUrl: './filters-modal.component.css',
})
export class FiltersModalComponent implements OnChanges {
  @Input() open = false;
  @Input() headers: string[] = [];
  @Input() config: FilterConfig = emptyFilterConfig();
  @Output() apply = new EventEmitter<FilterConfig>();
  @Output() closed = new EventEmitter<void>();

  hiddenCols = new Set<string>();
  filters: FilterRule[] = [];
  groupBy: string[] = [];
  metrics: MetricRule[] = [];

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['open'] && this.open) {
      this.resetWorkingStateFromConfig();
    }
  }

  private resetWorkingStateFromConfig(): void {
    this.hiddenCols = new Set(this.config.hiddenCols);
    this.filters = this.config.filters.map((f) => ({ ...f }));
    this.groupBy = [...this.config.groupBy];
    this.metrics = this.config.metrics.map((m) => ({ ...m }));
  }

  isHidden(header: string): boolean {
    return this.hiddenCols.has(header);
  }

  toggleColumn(header: string, checked: boolean): void {
    if (checked) this.hiddenCols.delete(header);
    else this.hiddenCols.add(header);
  }

  selectAllColumns(showAll: boolean): void {
    this.hiddenCols = showAll ? new Set() : new Set(this.headers);
  }

  addFilterRow(): void {
    this.filters.push({ col: this.headers[0] ?? '', op: 'eq', val: '' });
  }

  removeFilterRow(index: number): void {
    this.filters.splice(index, 1);
  }

  addGroupByRow(): void {
    this.groupBy.push(this.headers[0] ?? '');
  }

  removeGroupByRow(index: number): void {
    this.groupBy.splice(index, 1);
  }

  addMetricRow(): void {
    this.metrics.push({ col: this.headers[0] ?? '', func: 'sum' });
  }

  removeMetricRow(index: number): void {
    this.metrics.splice(index, 1);
  }

  private buildConfig(): FilterConfig {
    return {
      hiddenCols: this.headers.filter((h) => this.hiddenCols.has(h)),
      filters: this.filters.filter((f) => f.col && f.val),
      groupBy: [...new Set(this.groupBy.filter((g) => !!g))],
      metrics: this.metrics.filter((m) => m.col && m.func),
      sortCol: this.config.sortCol,
      sortDir: this.config.sortDir,
    };
  }

  applyPreset(type: 'account' | 'strategy' | 'account_strategy'): void {
    const accKey = this.headers.includes('account_id') ? 'account_id' : this.headers.includes('accountId') ? 'accountId' : null;
    const stratKey = this.headers.includes('strategy') ? 'strategy' : null;

    this.groupBy = [];
    this.metrics = [];
    this.filters = [];
    this.hiddenCols = new Set();

    if (type === 'account' && accKey) this.groupBy.push(accKey);
    else if (type === 'strategy' && stratKey) this.groupBy.push(stratKey);
    else if (type === 'account_strategy') {
      if (accKey) this.groupBy.push(accKey);
      if (stratKey) this.groupBy.push(stratKey);
    }

    if (this.headers.includes('total_pnl')) {
      this.metrics.push({ col: 'total_pnl', func: 'sum' });
    } else {
      if (this.headers.includes('realized_pnl')) this.metrics.push({ col: 'realized_pnl', func: 'sum' });
      if (this.headers.includes('unrealized_pnl')) this.metrics.push({ col: 'unrealized_pnl', func: 'sum' });
    }

    this.apply.emit(this.buildConfig());
  }

  submit(): void {
    this.apply.emit(this.buildConfig());
    this.closed.emit();
  }

  resetDefaults(): void {
    this.apply.emit(emptyFilterConfig());
    this.closed.emit();
  }

  cancel(): void {
    this.closed.emit();
  }
}
