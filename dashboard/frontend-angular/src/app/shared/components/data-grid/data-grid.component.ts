import {
  Component,
  HostListener,
  Input,
  OnChanges,
  SimpleChanges,
  inject,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { AuthService } from '../../../core/services/auth.service';
import { DataRow } from '../../../core/models';
import { FiltersModalComponent } from './filters-modal/filters-modal.component';
import { PlotModalComponent } from './plot-modal/plot-modal.component';
import { ChartOverlayComponent } from './chart-overlay/chart-overlay.component';
import { HumanizePipe } from '../../pipes/humanize.pipe';
import { runDataPipeline } from './data-pipeline';
import {
  FilterConfig,
  FilterOp,
  PlotConfig,
  SortDir,
  emptyFilterConfig,
  emptyPlotConfig,
  rowHeaders,
} from './grid.models';
import { loadSavedFilters, loadSavedPlotConfig, saveFilters, savePlotConfig } from './grid-storage';

interface CellDisplay {
  text: string;
  cls: string;
}

/**
 * Dynamic, self-contained data table: renders any array of flat JSON
 * objects, and owns the whole client-side pipeline the old js/app.js used
 * to run globally — WHERE filters, group-by/aggregation, sort, column
 * visibility, CSV export, and the plot overlay. Every trade-report page
 * feeds it rows and a `featureKey` (used to namespace localStorage
 * persistence, same keys as before).
 */
@Component({
  selector: 'app-data-grid',
  standalone: true,
  imports: [CommonModule, FormsModule, FiltersModalComponent, PlotModalComponent, ChartOverlayComponent, HumanizePipe],
  templateUrl: './data-grid.component.html',
  styleUrl: './data-grid.component.css',
})
export class DataGridComponent implements OnChanges {
  @Input() rows: DataRow[] = [];
  @Input() featureKey = '';
  @Input() featureLabel = '';
  @Input() emptyMessage = 'No records found.';

  private auth = inject(AuthService);

  filterConfig: FilterConfig = emptyFilterConfig();
  plotConfig: PlotConfig = emptyPlotConfig();
  displayRows: DataRow[] = [];
  rawHeaders: string[] = [];
  visibleHeaders: string[] = [];
  allDisplayHeaders: string[] = [];
  cellCache: CellDisplay[][] = [];

  filtersModalOpen = false;
  plotModalOpen = false;
  chartOverlayOpen = false;

  menuOpen = false;
  menuTop = 0;
  menuLeft = 0;
  menuColumn = '';
  quickOp: FilterOp = 'eq';
  quickVal = '';

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['featureKey']) {
      // The Filters modal is hidden, so drop anything only it could set or
      // undo (hidden columns, group-by, metrics). Sort and quick filters stay —
      // the column header menu still controls those.
      const saved = loadSavedFilters(this.auth.username, this.featureKey);
      this.filterConfig = { ...saved, hiddenCols: [], groupBy: [], metrics: [] };
      this.plotConfig = loadSavedPlotConfig(this.auth.username, this.featureKey);
    }
    this.recompute();
  }

  get displayLabel(): string {
    return this.featureLabel || this.featureKey.replace(/_/g, ' ');
  }

  private recompute(): void {
    this.rawHeaders = rowHeaders(this.rows);
    this.displayRows = runDataPipeline(this.rows, this.filterConfig);
    this.allDisplayHeaders = rowHeaders(this.displayRows);
    this.visibleHeaders = this.allDisplayHeaders.filter((h) => !this.filterConfig.hiddenCols.includes(h));
    this.cellCache = this.displayRows.map((row) => this.visibleHeaders.map((h) => this.formatCell(h, row[h])));
  }

  private formatCell(header: string, val: unknown): CellDisplay {
    if (val === null || val === undefined) return { text: '—', cls: 'muted' };

    if (typeof val === 'number') {
      const h = header.toLowerCase();
      if (h.includes('date')) return { text: String(val), cls: '' };
      if (h.includes('pnl') || h.includes('day_change') || h.includes('margin')) {
        const rounded = Math.round(val * 100) / 100;
        return {
          text: rounded.toLocaleString(),
          cls: rounded > 0 ? 'color-positive' : rounded < 0 ? 'color-negative' : '',
        };
      }
      if (h.includes('price') || h.includes('val')) {
        return { text: val.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }), cls: '' };
      }
      return { text: val.toLocaleString(), cls: '' };
    }

    return { text: String(val), cls: '' };
  }

  // ---------------------------------------------------------------
  // Header context menu — sort + quick filter
  // ---------------------------------------------------------------

  openHeaderMenu(event: MouseEvent, header: string): void {
    event.stopPropagation();
    this.menuColumn = header;
    this.quickVal = '';
    const menuWidth = 240;
    let left = event.clientX;
    if (left + menuWidth > window.innerWidth) left = window.innerWidth - menuWidth - 20;
    this.menuLeft = left;
    this.menuTop = event.clientY + 10;
    this.menuOpen = true;
  }

  @HostListener('document:click')
  closeHeaderMenu(): void {
    this.menuOpen = false;
  }

  applySort(dir: SortDir): void {
    this.filterConfig.sortCol = this.menuColumn;
    this.filterConfig.sortDir = dir;
    this.menuOpen = false;
    this.persistFilters();
  }

  applyQuickFilter(): void {
    if (!this.quickVal) {
      this.menuOpen = false;
      return;
    }
    this.filterConfig.filters.push({ col: this.menuColumn, op: this.quickOp, val: this.quickVal });
    this.menuOpen = false;
    this.persistFilters();
  }

  clearQuickFilter(): void {
    this.filterConfig.filters = this.filterConfig.filters.filter((f) => f.col !== this.menuColumn);
    this.menuOpen = false;
    this.persistFilters();
  }

  private persistFilters(): void {
    saveFilters(this.auth.username, this.featureKey, this.filterConfig);
    this.recompute();
  }

  // ---------------------------------------------------------------
  // Filters modal
  // ---------------------------------------------------------------

  onFiltersApply(config: FilterConfig): void {
    this.filterConfig = config;
    this.persistFilters();
  }

  // ---------------------------------------------------------------
  // Plot modal / overlay
  // ---------------------------------------------------------------

  openPlotModal(): void {
    if (this.displayRows.length === 0) return;
    this.plotModalOpen = true;
  }

  onPlotApply(config: PlotConfig): void {
    this.plotConfig = config;
    savePlotConfig(this.auth.username, this.featureKey, this.plotConfig);
    this.chartOverlayOpen = true;
  }

  // ---------------------------------------------------------------
  // CSV export — port of downloadCSV() from js/app.js
  // ---------------------------------------------------------------

  downloadCsv(): void {
    if (this.displayRows.length === 0) return;

    const headers = rowHeaders(this.displayRows).filter((h) => !this.filterConfig.hiddenCols.includes(h));
    const escapeCell = (val: unknown): string => {
      if (val === null || val === undefined) return '';
      const str = String(val);
      return /[",\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
    };

    const lines = [
      headers.map(escapeCell).join(','),
      ...this.displayRows.map((row) => headers.map((h) => escapeCell(row[h])).join(',')),
    ];

    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `${this.featureKey || 'data'}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }
}
