import { Inject, Injectable } from '@nestjs/common';
import type { Database } from 'better-sqlite3';
import { DATABASE_CONNECTION } from '../database.providers';

export type OptionType = 'CE' | 'PE';
export type TradeStatus = 'OPEN' | 'CLOSED';
export type ExitReason = 'MANUAL' | 'TARGET_HIT' | 'STOP_LOSS_HIT';

export interface Trade {
  id: number;
  instrument: string;
  exchange: string;
  tradingsymbol: string;
  symboltoken: string;
  option_type: OptionType;
  strike_price: number;
  expiry: string;
  lots: number;
  lot_size: number;
  quantity: number;
  target_points: number;
  stop_loss_points: number;
  target_price: number;
  stop_loss_price: number;
  entry_price: number;
  exit_price: number | null;
  ltp: number | null;
  status: TradeStatus;
  pnl: number | null;
  pnl_percent: number | null;
  entry_time: string;
  exit_time: string | null;
  exit_reason: ExitReason | null;
  created_at: string;
  updated_at: string;
}

export interface NewTradeInput {
  instrument: string;
  exchange: string;
  tradingsymbol: string;
  symboltoken: string;
  option_type: OptionType;
  strike_price: number;
  expiry: string;
  lots: number;
  lot_size: number;
  quantity: number;
  target_points: number;
  stop_loss_points: number;
  target_price: number;
  stop_loss_price: number;
  entry_price: number;
  entry_time: string;
}

@Injectable()
export class TradesDao {
  constructor(@Inject(DATABASE_CONNECTION) private readonly db: Database) {}

  insert(input: NewTradeInput): Trade {
    const result = this.db
      .prepare(
        `INSERT INTO trades (
          instrument, exchange, tradingsymbol, symboltoken, option_type, strike_price, expiry,
          lots, lot_size, quantity, target_points, stop_loss_points, target_price, stop_loss_price,
          entry_price, ltp, status, entry_time
        ) VALUES (
          @instrument, @exchange, @tradingsymbol, @symboltoken, @option_type, @strike_price, @expiry,
          @lots, @lot_size, @quantity, @target_points, @stop_loss_points, @target_price, @stop_loss_price,
          @entry_price, @entry_price, 'OPEN', @entry_time
        )`
      )
      .run(input);
    return this.getById(result.lastInsertRowid as number)!;
  }

  getById(id: number): Trade | undefined {
    return this.db.prepare(`SELECT * FROM trades WHERE id = ?`).get(id) as Trade | undefined;
  }

  getOpen(): Trade[] {
    return this.db
      .prepare(`SELECT * FROM trades WHERE status = 'OPEN' ORDER BY id DESC`)
      .all() as Trade[];
  }

  getOneOpen(): Trade | undefined {
    return this.db
      .prepare(`SELECT * FROM trades WHERE status = 'OPEN' ORDER BY id DESC LIMIT 1`)
      .get() as Trade | undefined;
  }

  getHistory(limit: number, offset: number): Trade[] {
    return this.db
      .prepare(`SELECT * FROM trades WHERE status = 'CLOSED' ORDER BY id DESC LIMIT ? OFFSET ?`)
      .all(limit, offset) as Trade[];
  }

  /** All trades entered on the given local calendar date (YYYY-MM-DD), open or closed. */
  getByDate(date: string): Trade[] {
    return this.db
      .prepare(`SELECT * FROM trades WHERE date(entry_time) = ? ORDER BY entry_time ASC`)
      .all(date) as Trade[];
  }

  /**
   * Deletes CLOSED trades entered on the given date. Deliberately excludes OPEN
   * trades — this is a journal cleanup action and must never remove an active
   * position out from under the live monitor/UI. Returns the number deleted.
   */
  deleteClosedByDate(date: string): number {
    const result = this.db
      .prepare(`DELETE FROM trades WHERE date(entry_time) = ? AND status = 'CLOSED'`)
      .run(date);
    return result.changes;
  }

  updateTick(id: number, ltp: number, pnl: number, pnlPercent: number): void {
    this.db
      .prepare(
        `UPDATE trades SET ltp = ?, pnl = ?, pnl_percent = ?, updated_at = datetime('now') WHERE id = ?`
      )
      .run(ltp, pnl, pnlPercent, id);
  }

  updateTargetStopLoss(
    id: number,
    targetPoints: number,
    stopLossPoints: number,
    targetPrice: number,
    stopLossPrice: number
  ): Trade {
    this.db
      .prepare(
        `UPDATE trades
         SET target_points = ?, stop_loss_points = ?, target_price = ?, stop_loss_price = ?,
             updated_at = datetime('now')
         WHERE id = ?`
      )
      .run(targetPoints, stopLossPoints, targetPrice, stopLossPrice, id);
    return this.getById(id)!;
  }

  close(
    id: number,
    exitPrice: number,
    pnl: number,
    pnlPercent: number,
    exitReason: ExitReason,
    exitTime: string
  ): Trade {
    this.db
      .prepare(
        `UPDATE trades
         SET status = 'CLOSED', exit_price = ?, ltp = ?, pnl = ?, pnl_percent = ?,
             exit_reason = ?, exit_time = ?, updated_at = datetime('now')
         WHERE id = ?`
      )
      .run(exitPrice, exitPrice, pnl, pnlPercent, exitReason, exitTime, id);
    return this.getById(id)!;
  }
}
