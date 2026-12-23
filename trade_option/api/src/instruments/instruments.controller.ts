import { Controller, Get } from '@nestjs/common';
import { InstrumentsService, DefaultInstrumentConfig } from './instruments.service';

@Controller('instruments')
export class InstrumentsController {
  constructor(private readonly instrumentsService: InstrumentsService) {}

  @Get('default')
  getDefault(): DefaultInstrumentConfig {
    return this.instrumentsService.getDefaultConfig();
  }
}
