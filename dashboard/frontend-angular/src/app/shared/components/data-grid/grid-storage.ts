import { FilterConfig, PlotConfig, emptyFilterConfig, emptyPlotConfig } from './grid.models';

/**
 * Per-user, per-report localStorage persistence — same key scheme as the
 * old js/app.js (`qa_filters_${username}_${featureKey}`,
 * `qa_plot_${username}_${featureKey}`).
 */
export function loadSavedFilters(username: string, featureKey: string): FilterConfig {
  const raw = localStorage.getItem(`qa_filters_${username}_${featureKey}`);
  if (!raw) return emptyFilterConfig();
  try {
    const parsed = JSON.parse(raw) as Partial<FilterConfig> & { groupBy?: string | string[] };
    // Legacy migration: force a singular string groupBy into an array.
    let groupBy: string[];
    if (typeof parsed.groupBy === 'string') {
      groupBy = parsed.groupBy ? [parsed.groupBy] : [];
    } else {
      groupBy = parsed.groupBy ?? [];
    }
    return {
      hiddenCols: parsed.hiddenCols ?? [],
      filters: parsed.filters ?? [],
      groupBy,
      metrics: parsed.metrics ?? [],
      sortCol: parsed.sortCol ?? '',
      sortDir: parsed.sortDir ?? 'asc',
    };
  } catch {
    return emptyFilterConfig();
  }
}

export function saveFilters(username: string, featureKey: string, config: FilterConfig): void {
  localStorage.setItem(`qa_filters_${username}_${featureKey}`, JSON.stringify(config));
}

export function loadSavedPlotConfig(username: string, featureKey: string): PlotConfig {
  const raw = localStorage.getItem(`qa_plot_${username}_${featureKey}`);
  if (!raw) return emptyPlotConfig();
  try {
    const parsed = JSON.parse(raw) as Partial<PlotConfig>;
    return {
      xAxis: parsed.xAxis ?? '',
      yAxes: Array.isArray(parsed.yAxes) ? parsed.yAxes : [],
      chartType: parsed.chartType ?? 'line',
    };
  } catch {
    return emptyPlotConfig();
  }
}

export function savePlotConfig(username: string, featureKey: string, config: PlotConfig): void {
  localStorage.setItem(`qa_plot_${username}_${featureKey}`, JSON.stringify(config));
}
