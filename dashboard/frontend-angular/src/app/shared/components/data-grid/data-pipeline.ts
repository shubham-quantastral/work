import { DataRow } from '../../../core/models';
import { FilterConfig } from './grid.models';

/**
 * Pure port of applyDataPipeline() from the old js/app.js: WHERE filters →
 * multi-dimensional group-by + aggregation → sort. Column-visibility is
 * applied separately at render time (it only hides columns, never rows).
 */
export function runDataPipeline(rawData: DataRow[], config: FilterConfig): DataRow[] {
  if (!rawData || rawData.length === 0) return [];

  let data = [...rawData];

  // 1. WHERE filters
  for (const rule of config.filters) {
    if (!rule.col || !rule.val) continue;
    const targets = String(rule.val).toLowerCase().split(',').map((s) => s.trim());
    data = data.filter((row) => {
      const val = String(row[rule.col] ?? '').toLowerCase();
      if (rule.op === 'eq') return targets.includes(val);
      if (rule.op === 'neq') return !targets.includes(val);
      if (rule.op === 'contains') return targets.some((tgt) => val.includes(tgt));
      return true;
    });
  }

  if (data.length === 0) return [];

  // 2. Multi-dimensional group-by + aggregation
  const groupKeys = config.groupBy;
  if (groupKeys && groupKeys.length > 0) {
    const groupMap: Record<string, DataRow> = {};
    const counts: Record<string, number> = {};

    for (const row of data) {
      const keyStr = groupKeys.map((g) => row[g] ?? 'Unknown').join(' | ');

      if (!groupMap[keyStr]) {
        // Clone the first row encountered so non-aggregated dimension
        // columns don't blank out.
        groupMap[keyStr] = { ...row };
        counts[keyStr] = 0;
        groupKeys.forEach((g) => (groupMap[keyStr][g] = row[g] ?? 'Unknown'));
        config.metrics.forEach((m) => {
          groupMap[keyStr][m.col] = m.func === 'min' ? Infinity : m.func === 'max' ? -Infinity : 0;
        });
      }
      counts[keyStr]++;

      config.metrics.forEach((m) => {
        const num = parseFloat(String(row[m.col]));
        if (isNaN(num)) return;
        const cur = groupMap[keyStr][m.col] as number;
        if (m.func === 'sum' || m.func === 'avg') groupMap[keyStr][m.col] = cur + num;
        if (m.func === 'min') groupMap[keyStr][m.col] = Math.min(cur, num);
        if (m.func === 'max') groupMap[keyStr][m.col] = Math.max(cur, num);
      });
    }

    Object.entries(groupMap).forEach(([keyStr, grp]) => {
      const count = counts[keyStr];
      config.metrics.forEach((m) => {
        if (m.func === 'avg' && count > 0) grp[m.col] = (grp[m.col] as number) / count;
        if (m.func === 'min' && grp[m.col] === Infinity) grp[m.col] = 0;
        if (m.func === 'max' && grp[m.col] === -Infinity) grp[m.col] = 0;
      });
    });

    data = Object.values(groupMap);
  }

  if (data.length === 0) return [];

  // 3. Sort
  const sCol = config.sortCol;
  if (sCol) {
    data = [...data].sort((a, b) => {
      let vA: unknown = a[sCol];
      let vB: unknown = b[sCol];
      if (vA == null) vA = '';
      if (vB == null) vB = '';

      if (typeof vA === 'number' && typeof vB === 'number') {
        return config.sortDir === 'asc' ? vA - vB : vB - vA;
      }
      const sA = String(vA).toLowerCase();
      const sB = String(vB).toLowerCase();
      if (sA < sB) return config.sortDir === 'asc' ? -1 : 1;
      if (sA > sB) return config.sortDir === 'asc' ? 1 : -1;
      return 0;
    });
  }

  return data;
}
