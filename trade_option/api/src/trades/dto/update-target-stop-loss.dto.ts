import { IsNumber, IsOptional, Min } from 'class-validator';

export class UpdateTargetStopLossDto {
  @IsOptional()
  @IsNumber()
  @Min(0)
  targetPoints?: number;

  @IsOptional()
  @IsNumber()
  @Min(0)
  stopLossPoints?: number;
}
