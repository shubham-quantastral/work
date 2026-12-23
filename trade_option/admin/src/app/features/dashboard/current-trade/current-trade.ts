import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges, signal } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { Trade } from '../../../core/models/trade.model';

export interface TargetStopLossUpdate {
  id: number;
  targetPoints: number;
  stopLossPoints: number;
}

@Component({
  selector: 'app-current-trade',
  standalone: true,
  imports: [DecimalPipe],
  templateUrl: './current-trade.html',
  styleUrl: './current-trade.scss',
})
export class CurrentTrade implements OnChanges {
  @Input() trade: Trade | null = null;
  @Input() exiting = false;
  @Input() compact = false;
  @Output() readonly exit = new EventEmitter<number>();
  @Output() readonly saveTargetSl = new EventEmitter<TargetStopLossUpdate>();

  readonly editing = signal(false);
  readonly targetPointsInput = signal(0);
  readonly stopLossPointsInput = signal(0);

  ngOnChanges(changes: SimpleChanges): void {
    const change = changes['trade'];
    if (!change) return;
    const prev = change.previousValue as Trade | null;
    const curr = change.currentValue as Trade | null;
    // Only reset edit mode when the trade actually closes or a different trade
    // opens — not on every live tick update to the same trade (same id), which
    // would otherwise boot the user out of the form mid-edit.
    if (!curr || prev?.id !== curr.id) {
      this.editing.set(false);
    }
  }

  startEdit(): void {
    if (!this.trade) return;
    this.targetPointsInput.set(this.trade.target_points);
    this.stopLossPointsInput.set(this.trade.stop_loss_points);
    this.editing.set(true);
  }

  cancelEdit(): void {
    this.editing.set(false);
  }

  onTargetInput(event: Event): void {
    this.targetPointsInput.set(Number((event.target as HTMLInputElement).value) || 0);
  }

  onStopLossInput(event: Event): void {
    this.stopLossPointsInput.set(Number((event.target as HTMLInputElement).value) || 0);
  }

  onSaveTargetSl(): void {
    if (!this.trade) return;
    this.saveTargetSl.emit({
      id: this.trade.id,
      targetPoints: this.targetPointsInput(),
      stopLossPoints: this.stopLossPointsInput(),
    });
    // Optimistic close — the dashboard shows an error banner if the save
    // actually fails, and the row will simply keep showing the old values.
    this.editing.set(false);
  }

  onExit(): void {
    if (this.trade) this.exit.emit(this.trade.id);
  }
}
