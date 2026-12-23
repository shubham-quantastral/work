import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ChartType, PlotConfig, emptyPlotConfig } from '../grid.models';
import { HumanizePipe } from '../../../pipes/humanize.pipe';
import { ToastService } from '../../../../core/services/toast.service';

/** "Configure Plot" modal — port of #plot-modal from the old dashboard.html. */
@Component({
  selector: 'app-plot-modal',
  standalone: true,
  imports: [CommonModule, FormsModule, HumanizePipe],
  templateUrl: './plot-modal.component.html',
  styleUrl: './plot-modal.component.css',
})
export class PlotModalComponent implements OnChanges {
  @Input() open = false;
  @Input() headers: string[] = [];
  @Input() config: PlotConfig = emptyPlotConfig();
  @Output() apply = new EventEmitter<PlotConfig>();
  @Output() closed = new EventEmitter<void>();

  private toast = inject(ToastService);

  xAxis = '';
  yAxes: string[] = [];
  chartType: ChartType = 'line';

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['open'] && this.open) {
      this.xAxis = this.config.xAxis || this.headers[0] || '';
      this.yAxes = [...this.config.yAxes];
      this.chartType = this.config.chartType || 'line';
    }
  }

  isYChecked(header: string): boolean {
    return this.yAxes.includes(header);
  }

  toggleY(header: string, checked: boolean): void {
    if (checked) {
      if (!this.yAxes.includes(header)) this.yAxes.push(header);
    } else {
      this.yAxes = this.yAxes.filter((h) => h !== header);
    }
  }

  submit(): void {
    if (!this.xAxis) {
      this.toast.error('Please select an X axis column.');
      return;
    }
    if (this.yAxes.length === 0) {
      this.toast.error('Please select at least one Y axis column.');
      return;
    }
    this.apply.emit({ xAxis: this.xAxis, yAxes: [...this.yAxes], chartType: this.chartType });
    this.closed.emit();
  }

  cancel(): void {
    this.closed.emit();
  }
}
