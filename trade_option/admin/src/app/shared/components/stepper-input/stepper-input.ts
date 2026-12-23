import { Component, forwardRef, input } from '@angular/core';
import { ControlValueAccessor, NG_VALUE_ACCESSOR } from '@angular/forms';

@Component({
  selector: 'app-stepper-input',
  templateUrl: './stepper-input.html',
  styleUrl: './stepper-input.scss',
  providers: [
    {
      provide: NG_VALUE_ACCESSOR,
      useExisting: forwardRef(() => StepperInput),
      multi: true,
    },
  ],
})
export class StepperInput implements ControlValueAccessor {
  readonly step = input(1);
  readonly min = input<number | null>(null);
  readonly compact = input(false);

  value = 0;
  disabled = false;

  private onChange: (value: number) => void = () => {};
  private onTouched: () => void = () => {};

  writeValue(value: number): void {
    this.value = value ?? 0;
  }

  registerOnChange(fn: (value: number) => void): void {
    this.onChange = fn;
  }

  registerOnTouched(fn: () => void): void {
    this.onTouched = fn;
  }

  setDisabledState(isDisabled: boolean): void {
    this.disabled = isDisabled;
  }

  onInput(raw: string): void {
    const parsed = Number(raw);
    this.value = Number.isFinite(parsed) ? parsed : 0;
    this.emit();
  }

  increment(): void {
    this.value += this.step();
    this.emit();
  }

  decrement(): void {
    const next = this.value - this.step();
    const min = this.min();
    this.value = min !== null ? Math.max(min, next) : next;
    this.emit();
  }

  private emit(): void {
    this.onChange(this.value);
    this.onTouched();
  }
}
