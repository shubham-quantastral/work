import { IsIn, IsNumber, Min } from 'class-validator';
import { OptionType } from '../../database/dao/trades.dao';

export class PlaceTradeDto {
  @IsIn(['CE', 'PE'])
  optionType!: OptionType;

  @IsNumber()
  @Min(0)
  strikePrice!: number;

  @IsNumber()
  @Min(1)
  lots!: number;

  @IsNumber()
  @Min(0)
  targetPoints!: number;

  @IsNumber()
  @Min(0)
  stopLossPoints!: number;
}
