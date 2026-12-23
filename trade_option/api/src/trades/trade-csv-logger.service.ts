import { Injectable, Logger } from '@nestjs/common';
import * as fs from 'fs';
import * as path from 'path';
import { Trade } from '../database/dao/trades.dao';
import { csvEscape } from './csv.util';

const CSV_PATH = path.resolve(process.cwd(), 'data/trades_log.csv');

const HEADER = [
  'timestamp',
  'action',
  'trade_id',
  'instrument',
  'tradingsymbol',
  'option_type',
  'strike_price',
  'lots',
  'quantity',
  'entry_price',
  'exit_price',
  'target_points',
  'stop_loss_points',
  'pnl',
  'pnl_percent',
  'exit_reason',
].join(',');

@Injectable()
export class TradeCsvLoggerService {
  private readonly logger = new Logger(TradeCsvLoggerService.name);
  // Cached so we only ever stat/create the file once per process, not on every trade.
  private headerReady: Promise<void> | null = null;

  private ensureHeader(): Promise<void> {
    if (!this.headerReady) {
      this.headerReady = (async () => {
        await fs.promises.mkdir(path.dirname(CSV_PATH), { recursive: true });
        if (!fs.existsSync(CSV_PATH)) {
          await fs.promises.writeFile(CSV_PATH, HEADER + '\n');
        }
      })();
    }
    return this.headerReady;
  }

  private async writeRow(action: 'OPEN' | 'CLOSE', trade: Trade): Promise<void> {
    await this.ensureHeader();
    const row = [
      new Date().toISOString(),
      action,
      trade.id,
      trade.instrument,
      trade.tradingsymbol,
      trade.option_type,
      trade.strike_price,
      trade.lots,
      trade.quantity,
      trade.entry_price,
      trade.exit_price ?? '',
      trade.target_points,
      trade.stop_loss_points,
      trade.pnl ?? '',
      trade.pnl_percent ?? '',
      trade.exit_reason ?? '',
    ]
      .map(csvEscape)
      .join(',');
    await fs.promises.appendFile(CSV_PATH, row + '\n');
  }

  /**
   * Fire-and-forget: SQLite (already written by the time this is called) is the
   * source of truth, so buy/exit requests shouldn't wait on this audit-trail write.
   */
  private appendRow(action: 'OPEN' | 'CLOSE', trade: Trade): void {
    void this.writeRow(action, trade).catch((err) =>
      this.logger.error(`failed to append CSV row: ${err instanceof Error ? err.message : err}`)
    );
  }

  logOpen(trade: Trade): void {
    this.appendRow('OPEN', trade);
  }

  logClose(trade: Trade): void {
    this.appendRow('CLOSE', trade);
  }
}
