import type { ECharts, EChartsOption } from "echarts";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { loadECharts } from "../../../charts/echartsLoader";
import { readChartTokens, type ChartTokens } from "../../../charts/theme";
import { useTheme } from "../../../theme/store";
import { distinctColours } from "../../lib/chartColours";

/** The theme's colours for so many groups, the same in a chart and in the table under it. */
export function useGroupColours(count: number): string[] {
  const { key } = useTheme();
  // The theme's values are read from the page, which changes with `key`.
  return useMemo(() => (key ? distinctColours(readChartTokens(), count) : []), [key, count]);
}

/** A chart alone: its view has the heading and the choices, and the table below it has every figure. */
export const Drawing: React.FC<{
  /** What it shows, for a screen reader. */
  summary: string;
  build: (tokens: ChartTokens) => EChartsOption;
  /** A part or bar was pressed, by its place. */
  onPick?: (index: number) => void;
}> = ({ summary, build, onPick }) => {
  const { key } = useTheme();
  const box = useRef<HTMLDivElement>(null);
  const [chart, setChart] = useState<ECharts | null>(null);
  const [failed, setFailed] = useState(false);
  const pick = useRef(onPick);
  pick.current = onPick;

  useEffect(() => {
    const place = box.current;
    if (!place) return;
    let drawn: ECharts | null = null;
    let gone = false;
    const sizes = new ResizeObserver(() => drawn?.resize());
    const start = async () => {
      const echarts = await loadECharts();
      if (gone) return;
      drawn = echarts.init(place, undefined, { renderer: "svg" });
      sizes.observe(place);
      let told: number | null = null;
      drawn.on("click", ({ dataIndex }) => {
        // A finger can't hover: the first tap says what it is, and the second opens it.
        const tells = window.matchMedia("(hover: none)").matches && told !== dataIndex;
        told = dataIndex;
        if (!tells) pick.current?.(dataIndex);
      });
      setChart(drawn);
    };
    start().catch(() => setFailed(!gone));
    return () => {
      gone = true;
      sizes.disconnect();
      drawn?.dispose();
    };
  }, []);

  useEffect(() => {
    if (!chart || !key) return;
    const tokens = readChartTokens();
    chart.setOption({ animation: false, textStyle: { fontFamily: tokens.font }, ...build(tokens) }, true);
  }, [chart, key, build]);

  if (failed) {
    return <p role="alert" className="py-8 text-center text-sm text-ink-muted">The chart couldn&apos;t be loaded. Its figures are in the table.</p>;
  }
  return <div ref={box} role="img" aria-label={summary} className="h-80 w-full sm:h-[23rem]" />;
};
