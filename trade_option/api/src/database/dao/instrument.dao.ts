import { Inject, Injectable } from '@nestjs/common';
import type { Database } from 'better-sqlite3';
import { DATABASE_CONNECTION } from '../database.providers';

export interface InstrumentCacheRow {
  token: string;
  exch_seg: string;
  symbol: string;
  name: string;
  expiry: string | null;
  expiry_date: string | null;
  strike: number | null;
  lotsize: number | null;
  instrumenttype: string | null;
  tick_size: number | null;
  synced_at: string;
}

export interface InstrumentConfigRow {
  instrument: string;
  exchange: string;
  strike_step: number;
  is_active: number;
}

@Injectable()
export class InstrumentDao {
  constructor(@Inject(DATABASE_CONNECTION) private readonly db: Database) {}

  getConfig(instrument: string): InstrumentConfigRow | undefined {
    return this.db
      .prepare(`SELECT * FROM instrument_config WHERE instrument = ?`)
      .get(instrument) as InstrumentConfigRow | undefined;
  }

  replaceCacheForInstrument(
    instrument: string,
    rows: Omit<InstrumentCacheRow, 'synced_at'>[]
  ): void {
    const syncedAt = new Date().toISOString();
    const tx = this.db.transaction(() => {
      this.db.prepare(`DELETE FROM instrument_cache WHERE name = ?`).run(instrument);
      const insert = this.db.prepare(
        `INSERT INTO instrument_cache (token, exch_seg, symbol, name, expiry, expiry_date, strike, lotsize, instrumenttype, tick_size, synced_at)
         VALUES (@token, @exch_seg, @symbol, @name, @expiry, @expiry_date, @strike, @lotsize, @instrumenttype, @tick_size, @synced_at)`
      );
      for (const row of rows) {
        insert.run({ ...row, synced_at: syncedAt });
      }
    });
    tx();
  }

  findLastSyncedAt(instrument: string): string | undefined {
    const row = this.db
      .prepare(
        `SELECT synced_at FROM instrument_cache WHERE name = ? ORDER BY synced_at DESC LIMIT 1`
      )
      .get(instrument) as { synced_at: string } | undefined;
    return row?.synced_at;
  }

  resolveToken(
    instrument: string,
    optionType: 'CE' | 'PE',
    strike: number,
    expiry: string
  ): InstrumentCacheRow | undefined {
    return this.db
      .prepare(
        `SELECT * FROM instrument_cache
         WHERE name = ? AND instrumenttype = 'OPTIDX' AND strike = ? AND expiry = ? AND symbol LIKE ?`
      )
      .get(instrument, strike, expiry, `%${optionType}`) as InstrumentCacheRow | undefined;
  }

  nearestUpcomingExpiry(instrument: string): { expiry: string; lotsize: number } | undefined {
    const today = new Date().toISOString().slice(0, 10);
    return this.db
      .prepare(
        `SELECT expiry, lotsize FROM instrument_cache
         WHERE name = ? AND instrumenttype = 'OPTIDX' AND expiry_date >= ?
         ORDER BY expiry_date ASC LIMIT 1`
      )
      .get(instrument, today) as { expiry: string; lotsize: number } | undefined;
  }
}
