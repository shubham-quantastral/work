import {
  Component,
  ElementRef,
  EventEmitter,
  HostListener,
  Input,
  OnChanges,
  OnDestroy,
  Output,
  SimpleChanges,
  ViewChild,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import ApexCharts from 'apexcharts';
import { DataRow } from '../../../../core/models';
import { HumanizePipe } from '../../../pipes/humanize.pipe';
import { PlotConfig } from '../grid.models';

const PLOT_COLORS = [
  '#2563eb', '#dc2626', '#16a34a', '#d97706',
  '#7c3aed', '#0891b2', '#db2777', '#65a30d',
  '#9333ea', '#0284c7',
];

/**
 * Full-screen ApexCharts overlay — port of openChartOverlay()/
 * toggleChartFullscreen() from the old js/app.js.
 */
@Component({
  selector: 'app-chart-overlay',
  standalone: true,
  imports: [CommonModule, HumanizePipe],
  templateUrl: './chart-overlay.component.html',
  styleUrl: './chart-overlay.component.css',
})
export class ChartOverlayComponent implements OnChanges, OnDestroy {
  @Input() open = false;
  @Input() data: DataRow[] = [];
  @Input() config: PlotConfig = { xAxis: '', yAxes: [], chartType: 'line' };
  @Input() featureLabel = 'Plot';
  @Output() closed = new EventEmitter<void>();

  @ViewChild('chartEl') chartEl?: ElementRef<HTMLDivElement>;
  @ViewChild('overlayEl') overlayEl?: ElementRef<HTMLDivElement>;

  fullscreen = false;
  private chart: ApexCharts | null = null;

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['open'] && this.open) {
      // Wait a tick so the chart container has been rendered/sized.
      setTimeout(() => this.render(), 0);
    }
    if (!this.open) {
      this.destroyChart();
    }
  }

  ngOnDestroy(): void {
    this.destroyChart();
  }

  get meta(): string {
    return `${this.data.length} rows · ${this.config.chartType}`;
  }

  get title(): string {
    const { xAxis, yAxes } = this.config;
    return `${this.featureLabel} — ${xAxis.replace(/_/g, ' ')} vs ${yAxes.map((y) => y.replace(/_/g, ' ')).join(', ')}`;
  }

  private destroyChart(): void {
    if (this.chart) {
      this.chart.destroy();
      this.chart = null;
    }
  }

  private render(): void {
    this.destroyChart();
    const el = this.chartEl?.nativeElement;
    if (!el || !this.data.length) return;

    const { xAxis, yAxes, chartType } = this.config;
    const isScatter = chartType === 'scatter';

    const labels = this.data.map((row) => {
      const v = row[xAxis];
      return v === null || v === undefined ? '—' : String(v);
    });

    const series = yAxes.map((col) => ({
      name: col.replace(/_/g, ' '),
      data: isScatter
        ? this.data.map((row, i) => [labels[i], parseFloat(String(row[col])) || 0])
        : this.data.map((row) => parseFloat(String(row[col])) || 0),
    }));

    const apexType = chartType === 'line' ? 'area' : chartType;

    const options = {
      series,
      chart: {
        type: apexType,
        height: '100%',
        foreColor: '#1e293b',
        background: '#ffffff',
        toolbar: {
          show: true,
          tools: { download: true, selection: true, zoom: true, zoomin: true, zoomout: true, pan: true, reset: true },
          export: {
            csv: { filename: this.featureLabel },
            svg: { filename: this.featureLabel },
            png: { filename: this.featureLabel },
          },
        },
        selection: { enabled: true, type: 'xy' },
        zoom: { enabled: true, type: 'xy', autoScaleYaxis: true },
        animations: { enabled: true, easing: 'easeinout', speed: 500, dynamicAnimation: { speed: 250 } },
        fontFamily: 'Inter, sans-serif',
      },
      colors: PLOT_COLORS,
      dataLabels: { enabled: false },
      stroke: {
        curve: apexType === 'area' ? 'smooth' : 'straight',
        width: apexType === 'area' ? 2 : apexType === 'scatter' ? 0 : 2,
      },
      fill: {
        type: apexType === 'area' ? 'gradient' : 'solid',
        gradient: { shadeIntensity: 0, type: 'vertical', opacityFrom: 0.18, opacityTo: 0.01, stops: [0, 100] },
      },
      xaxis: {
        categories: isScatter ? undefined : labels,
        tickAmount: Math.min(15, labels.length),
        labels: {
          style: { colors: '#475569', fontFamily: 'Inter, sans-serif', fontSize: '11px' },
          rotate: -30,
          hideOverlappingLabels: true,
        },
        axisBorder: { show: true, color: '#cbd5e1', height: 1 },
        axisTicks: { show: true, color: '#cbd5e1' },
        crosshairs: { show: true, stroke: { color: '#94a3b8', width: 1, dashArray: 3 } },
      },
      yaxis: {
        labels: {
          style: { colors: '#475569', fontFamily: 'Inter, sans-serif', fontSize: '11px' },
          formatter: (val: number) =>
            typeof val === 'number' ? val.toLocaleString(undefined, { maximumFractionDigits: 2 }) : val,
        },
        axisBorder: { show: true, color: '#cbd5e1' },
        axisTicks: { show: true, color: '#cbd5e1' },
      },
      grid: {
        borderColor: '#e2e8f0',
        strokeDashArray: 4,
        xaxis: { lines: { show: true } },
        yaxis: { lines: { show: true } },
        padding: { top: 4, right: 20, bottom: 4, left: 10 },
      },
      theme: { mode: 'light' },
      tooltip: {
        theme: 'light',
        style: { fontFamily: 'Inter, sans-serif', fontSize: '12px' },
        y: {
          formatter: (val: number) =>
            typeof val === 'number' ? val.toLocaleString(undefined, { maximumFractionDigits: 4 }) : val,
        },
        marker: { show: true },
      },
      legend: {
        position: 'top',
        horizontalAlign: 'right',
        fontFamily: 'Inter, sans-serif',
        fontSize: '12px',
        fontWeight: 500,
        labels: { colors: '#334155' },
        markers: { radius: 3 },
        itemMargin: { horizontal: 12 },
      },
      markers: {
        size: apexType === 'scatter' ? 5 : 0,
        strokeWidth: 0,
        hover: { size: 6, sizeOffset: 2 },
      },
    };

    this.chart = new ApexCharts(el, options);
    this.chart.render();
  }

  toggleFullscreen(): void {
    const overlay = this.overlayEl?.nativeElement;
    if (!overlay) return;

    if (!document.fullscreenElement) {
      overlay.requestFullscreen().catch(() => {
        this.fullscreen = !this.fullscreen;
      });
    } else {
      document.exitFullscreen();
      this.fullscreen = false;
    }
    setTimeout(() => this.chart?.updateOptions({}, true, true), 350);
  }

  @HostListener('document:fullscreenchange')
  onFullscreenChange(): void {
    if (!document.fullscreenElement) this.fullscreen = false;
  }

  close(): void {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    this.fullscreen = false;
    this.destroyChart();
    this.closed.emit();
  }

  backdropClick(event: MouseEvent): void {
    if (event.target === event.currentTarget) this.close();
  }
}
