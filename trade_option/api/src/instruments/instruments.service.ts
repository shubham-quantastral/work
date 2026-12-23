import { Injectable, ServiceUnavailableException } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { InstrumentDao, InstrumentCacheRow } from '../database/dao/instrument.dao';

export interface DefaultInstrumentConfig {
  instrument: string;
  exchange: string;
  expiry: string;
  lotSize: number;
  strikeStep: number;
}

@Injectable()
export class InstrumentsService {
  constructor(
    private readonly instrumentDao: InstrumentDao,
    private readonly config: ConfigService
  ) {}

  getDefaultConfig(
    instrument: string = this.config.get<string>('instrument')!
  ): DefaultInstrumentConfig {
    const config = this.instrumentDao.getConfig(instrument);
    const nearest = this.instrumentDao.nearestUpcomingExpiry(instrument);

    if (!nearest) {
      throw new ServiceUnavailableException(
        `No instrument_cache rows found for ${instrument} yet — has the scrip master synced?`
      );
    }

    return {
      instrument,
      exchange: config?.exchange ?? this.config.get<string>('exchange')!,
      expiry: nearest.expiry,
      lotSize: nearest.lotsize,
      strikeStep: config?.strike_step ?? this.config.get<number>('strikeStep')!,
    };
  }

  resolveToken(
    instrument: string,
    optionType: 'CE' | 'PE',
    strikePrice: number,
    expiry: string
  ): InstrumentCacheRow {
    const row = this.instrumentDao.resolveToken(instrument, optionType, strikePrice, expiry);
    if (!row) {
      throw new ServiceUnavailableException(
        `Could not resolve symboltoken for ${instrument} ${strikePrice}${optionType} expiring ${expiry}`
      );
    }
    return row;
  }
}
