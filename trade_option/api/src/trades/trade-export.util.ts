import { Trade } from '../database/dao/trades.dao';
import { csvEscape } from './csv.util';

const HEADER = [
  'trade_id',
  'instrument',
  'tradingsymbol',
  'option_type',
  'strike_price',
  'expiry',
  'lots',
  'quantity',
  'entry_price',
  'entry_time',
  'exit_price',
  'exit_time',
  'target_points',
  'stop_loss_points',
  'pnl',
  'pnl_percent',
  'status',
  'exit_reason',
].join(',');

/** One row per trade (not one per open/close event, unlike the CSV audit log). */
export function tradesToCsv(trades: Trade[]): string {
  const rows = trades.map((trade) =>
    [
      trade.id,
      trade.instrument,
      trade.tradingsymbol,
      trade.option_type,
      trade.strike_price,
      trade.expiry,
      trade.lots,
      trade.quantity,
      trade.entry_price,
      trade.entry_time,
      trade.exit_price ?? '',
      trade.exit_time ?? '',
      trade.target_points,
      trade.stop_loss_points,
      trade.pnl ?? '',
      trade.pnl_percent ?? '',
      trade.status,
      trade.exit_reason ?? '',
    ]
      .map(csvEscape)
      .join(',')
  );
  return [HEADER, ...rows].join('\n') + '\n';
}
