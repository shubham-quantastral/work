import { Injectable, Logger, OnModuleInit } from '@nestjs/common';
import { Cron } from '@nestjs/schedule';
import { ConfigService } from '@nestjs/config';
import axios from 'axios';
import { SCRIP_MASTER_URL, OPTION_INSTRUMENT_TYPE, SCRIP_MASTER_SYNC_CRON } from '../config/constants';
import { InstrumentDao } from '../database/dao/instrument.dao';

interface RawScripRow {
  token: string;
  symbol: string;
  name: string;
  expiry: string;
  strike: string;
  lotsize: string;
  instrumenttype: string;
  exch_seg: string;
  tick_size: string;
}

const MONTHS: Record<string, string> = {
  JAN: '01', FEB: '02', MAR: '03', APR: '04', MAY: '05', JUN: '06',
  JUL: '07', AUG: '08', SEP: '09', OCT: '10', NOV: '11', DEC: '12',
};

function toIsoDate(angelExpiry: string): string | null {
  // Angel One expiry format: DDMMMYYYY, e.g. '28AUG2025'
  const match = /^(\d{2})([A-Z]{3})(\d{4})$/.exec(angelExpiry);
  if (!match) return null;
  const [, day, mon, year] = match;
  const month = MONTHS[mon];
  if (!month) return null;
  return `${year}-${month}-${day}`;
}

@Injectable()
export class ScripMasterService implements OnModuleInit {
  private readonly logger = new Logger(ScripMasterService.name);

  constructor(
    private readonly instrumentDao: InstrumentDao,
    private readonly config: ConfigService
  ) {}

  async onModuleInit(): Promise<void> {
    await this.syncIfStale();
  }

  async sync(instrument: string = this.config.get<string>('instrument')!): Promise<number> {
    this.logger.log(`downloading scrip master for ${instrument}...`);
    const res = await axios.get<RawScripRow[]>(SCRIP_MASTER_URL, { timeout: 60_000 });
    const rows = res.data.filter(
      (row) => row.name === instrument && row.instrumenttype === OPTION_INSTRUMENT_TYPE
    );

    const mapped = rows.map((row) => ({
      token: row.token,
      exch_seg: row.exch_seg,
      symbol: row.symbol,
      name: row.name,
      expiry: row.expiry,
      expiry_date: toIsoDate(row.expiry),
      // Angel One represents strike price as actual_strike * 100 in the scrip master
      strike: Number(row.strike) / 100,
      lotsize: Number(row.lotsize),
      instrumenttype: row.instrumenttype,
      tick_size: Number(row.tick_size),
    }));

    this.instrumentDao.replaceCacheForInstrument(instrument, mapped);
    this.logger.log(`synced ${mapped.length} rows for ${instrument}`);
    return mapped.length;
  }

  @Cron(SCRIP_MASTER_SYNC_CRON)
  async syncIfStale(
    instrument: string = this.config.get<string>('instrument')!,
    maxAgeMs: number = 20 * 60 * 60 * 1000
  ): Promise<void> {
    const lastSynced = this.instrumentDao.findLastSyncedAt(instrument);
    if (!lastSynced || Date.now() - new Date(lastSynced).getTime() > maxAgeMs) {
      await this.sync(instrument);
    } else {
      this.logger.log(`cache fresh (last synced ${lastSynced})`);
    }
  }
}
