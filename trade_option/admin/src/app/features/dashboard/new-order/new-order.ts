import { Component, EventEmitter, Input, OnChanges, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { StepperInput } from '../../../shared/components/stepper-input/stepper-input';
import { InstrumentConfig } from '../../../core/models/instrument-config.model';
import { OptionType, PlaceTradeRequest } from '../../../core/models/trade.model';

interface OrderFormState {
  strikePrice: number;
  lots: number;
  targetPoints: number;
  stopLossPoints: number;
}

function defaultFormState(): OrderFormState {
  return { strikePrice: 0, lots: 1, targetPoints: 100, stopLossPoints: 50 };
}

@Component({
  selector: 'app-new-order',
  standalone: true,
  imports: [FormsModule, StepperInput],
  templateUrl: './new-order.html',
  styleUrl: './new-order.scss',
})
export class NewOrder implements OnChanges {
  @Input() instrument: InstrumentConfig | null = null;
  @Input() disabled = false;
  @Input() submitting = false;
  @Input() compact = false;
  @Output() readonly place = new EventEmitter<PlaceTradeRequest>();

  optionType: OptionType = 'CE';

  // Each tab (CALL/PUT) keeps its own strike/lot/target/SL so switching tabs
  // doesn't bleed one side's values into the other.
  private readonly formState: Record<OptionType, OrderFormState> = {
    CE: defaultFormState(),
    PE: defaultFormState(),
  };

  get strikePrice(): number {
    return this.formState[this.optionType].strikePrice;
  }
  set strikePrice(value: number) {
    this.formState[this.optionType].strikePrice = value;
  }

  get lots(): number {
    return this.formState[this.optionType].lots;
  }
  set lots(value: number) {
    this.formState[this.optionType].lots = value;
  }

  get targetPoints(): number {
    return this.formState[this.optionType].targetPoints;
  }
  set targetPoints(value: number) {
    this.formState[this.optionType].targetPoints = value;
  }

  get stopLossPoints(): number {
    return this.formState[this.optionType].stopLossPoints;
  }
  set stopLossPoints(value: number) {
    this.formState[this.optionType].stopLossPoints = value;
  }

  ngOnChanges(): void {
    if (!this.instrument) return;
    for (const type of ['CE', 'PE'] as const) {
      if (!this.formState[type].strikePrice) {
        this.formState[type].strikePrice = this.roundToStrikeStep(this.instrument.strikeStep * 500);
      }
    }
  }

  private roundToStrikeStep(value: number): number {
    const step = this.instrument?.strikeStep ?? 50;
    return Math.round(value / step) * step;
  }

  selectOptionType(type: OptionType): void {
    this.optionType = type;
  }

  submit(): void {
    this.place.emit({
      optionType: this.optionType,
      strikePrice: this.strikePrice,
      lots: this.lots,
      targetPoints: this.targetPoints,
      stopLossPoints: this.stopLossPoints,
    });
  }
}
