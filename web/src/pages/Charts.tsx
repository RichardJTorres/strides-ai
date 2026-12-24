import type { Mode, ThemeConfig } from "../App";
import CardioCharts from "./charts/CardioCharts";

interface Props {
  mode: Mode;
  theme: ThemeConfig;
  /** The open tab from the URL (`#analytics/progress`), or null for the default. */
  routeParam?: string | null;
}

export default function Charts({ mode, theme, routeParam }: Props) {
  return <CardioCharts mode={mode} theme={theme} routeParam={routeParam} />;
}
