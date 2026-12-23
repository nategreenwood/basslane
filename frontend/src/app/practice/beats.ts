import { Chart } from '../models';

/** The parts of a chart that say where its bars are. */
export type BarGrid = Pick<Chart, 'downbeatPhase' | 'beatsPerBar' | 'beatBar' | 'beatNum'>;

/** Bar and beat number (both from 1) of the beat at `beatIndex`; bar 0 and below is the pickup. */
export function barInfo(chart: BarGrid, beatIndex: number): { bar: number; beat: number } {
  // charts from an imported tab carry the tab's own bar and beat numbers (time signatures, repeats)
  const { beatBar, beatNum } = chart;
  if (beatBar && beatNum && beatIndex >= 0 && beatIndex < beatBar.length)
    return { bar: beatBar[beatIndex], beat: beatNum[beatIndex] };
  const rel = beatIndex - chart.downbeatPhase;
  const per = chart.beatsPerBar || 4;
  return { bar: Math.floor(rel / per) + 1, beat: (((rel % per) + per) % per) + 1 };
}
