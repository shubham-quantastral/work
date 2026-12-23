import { Module } from '@nestjs/common';
import { TradesGateway } from './trades.gateway';
import { AuthModule } from '../auth/auth.module';

@Module({
  imports: [AuthModule],
  providers: [TradesGateway],
})
export class WsModule {}
