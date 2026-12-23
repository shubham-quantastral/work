import { DataRow } from '../../../core/models';

export type FilterOp = 'eq' | 'neq' | 'contains';
export type MetricFunc = 'sum' | 'avg' | 'min' | 'max';
export type SortDir = 'asc' | 'desc';
export type ChartType = 'line' | 'bar' | 'scatter';

export interface FilterRule {
  col: string;
  op: FilterOp;
  val: string;
}

export interface MetricRule {
  col: string;
  func: MetricFunc;
}

export interface FilterConfig {
  hiddenCols: string[];
  filters: FilterRule[];
  groupBy: string[];
  metrics: MetricRule[];
  sortCol: string;
  sortDir: SortDir;
}

export interface PlotConfig {
  xAxis: string;
  yAxes: string[];
  chartType: ChartType;
}

export function emptyFilterConfig(): FilterConfig {
  return { hiddenCols: [], filters: [], groupBy: [], metrics: [], sortCol: '', sortDir: 'asc' };
}

export function emptyPlotConfig(): PlotConfig {
  return { xAxis: '', yAxes: [], chartType: 'line' };
}

export function rowHeaders(rows: DataRow[]): string[] {
  return rows.length ? Object.keys(rows[0]) : [];
}
