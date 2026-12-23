import {
  BadRequestException,
  Body,
  Controller,
  Delete,
  Get,
  HttpCode,
  HttpStatus,
  Param,
  ParseIntPipe,
  Patch,
  Post,
  Query,
  Res,
} from '@nestjs/common';
import { Response } from 'express';
import { TradesService } from './trades.service';
import { PlaceTradeDto } from './dto/place-trade.dto';
import { UpdateTargetStopLossDto } from './dto/update-target-stop-loss.dto';
import { Trade } from '../database/dao/trades.dao';
import { tradesToCsv } from './trade-export.util';

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

@Controller('trades')
export class TradesController {
  constructor(private readonly tradesService: TradesService) {}

  @Get('current')
  getCurrent(): Trade | null {
    return this.tradesService.getCurrent() ?? null;
  }

  @Get('history')
  getHistory(
    @Query('limit') limit = '50',
    @Query('offset') offset = '0'
  ): Trade[] {
    return this.tradesService.getHistory(Number(limit), Number(offset));
  }

  @Get('export')
  exportByDate(@Query('date') date: string, @Res() res: Response): void {
    if (!date || !DATE_RE.test(date)) {
      throw new BadRequestException('date query param is required in YYYY-MM-DD format');
    }
    const trades = this.tradesService.getByDate(date);
    const csv = tradesToCsv(trades);
    res.setHeader('Content-Type', 'text/csv');
    res.setHeader('Content-Disposition', `attachment; filename="trades-${date}.csv"`);
    res.send(csv);
  }

  @Delete()
  deleteByDate(@Query('date') date: string): { deleted: number } {
    if (!date || !DATE_RE.test(date)) {
      throw new BadRequestException('date query param is required in YYYY-MM-DD format');
    }
    return { deleted: this.tradesService.deleteClosedByDate(date) };
  }

  @Post()
  placeTrade(@Body() dto: PlaceTradeDto): Promise<Trade> {
    return this.tradesService.placeTrade(dto);
  }

  @Post(':id/exit')
  @HttpCode(HttpStatus.OK)
  exitTrade(@Param('id', ParseIntPipe) id: number): Promise<Trade> {
    return this.tradesService.exitTrade(id);
  }

  @Patch(':id')
  updateTargetStopLoss(
    @Param('id', ParseIntPipe) id: number,
    @Body() dto: UpdateTargetStopLossDto
  ): Promise<Trade> {
    if (dto.targetPoints === undefined && dto.stopLossPoints === undefined) {
      throw new BadRequestException('Provide targetPoints and/or stopLossPoints');
    }
    return this.tradesService.updateTargetStopLoss(id, dto);
  }
}
