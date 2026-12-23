import { Module } from '@nestjs/common';
import { AngelOneClientService } from './angelone-client.service';
import { AngelOneSessionService } from './angelone-session.service';
import { AngelOneSocketService } from './angelone-socket.service';
import { ScripMasterService } from './scrip-master.service';

@Module({
  providers: [
    AngelOneClientService,
    AngelOneSessionService,
    AngelOneSocketService,
    ScripMasterService,
  ],
  exports: [AngelOneClientService, AngelOneSessionService, AngelOneSocketService],
})
export class AngelOneModule {}
