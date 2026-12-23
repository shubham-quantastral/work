import { Pipe, PipeTransform } from '@angular/core';

/** `some_col_name` -> `some col name` — used for header/label display everywhere. */
@Pipe({ name: 'humanize', standalone: true })
export class HumanizePipe implements PipeTransform {
  transform(value: string | null | undefined): string {
    return (value ?? '').replace(/_/g, ' ');
  }
}
