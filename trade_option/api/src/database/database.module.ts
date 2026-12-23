import { Global, Module } from '@nestjs/common';
import { databaseProviders, DATABASE_CONNECTION } from './database.providers';
import { TradesDao } from './dao/trades.dao';
import { InstrumentDao } from './dao/instrument.dao';
import { BrokerSessionDao } from './dao/broker-session.dao';

@Global()
@Module({
  providers: [...databaseProviders, TradesDao, InstrumentDao, BrokerSessionDao],
  exports: [DATABASE_CONNECTION, TradesDao, InstrumentDao, BrokerSessionDao],
})
export class DatabaseModule {}
