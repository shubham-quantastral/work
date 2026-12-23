import { Module } from '@nestjs/common';
import { TradesController } from './trades.controller';
import { TradesService } from './trades.service';
import { TradeMonitorService } from './trade-monitor.service';
import { TradeCsvLoggerService } from './trade-csv-logger.service';
import { PaperOrderExecutorService } from './paper-order-executor.service';
import { ORDER_EXECUTOR } from './order-executor';
import { InstrumentsModule } from '../instruments/instruments.module';
import { AngelOneModule } from '../angelone/angelone.module';

@Module({
  imports: [InstrumentsModule, AngelOneModule],
  controllers: [TradesController],
  providers: [
    TradesService,
    TradeMonitorService,
    TradeCsvLoggerService,
    PaperOrderExecutorService,
    { provide: ORDER_EXECUTOR, useExisting: PaperOrderExecutorService },
  ],
  exports: [TradesService],
})
export class TradesModule {}
