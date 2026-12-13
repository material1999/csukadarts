/** "—" for missing values, otherwise the value. */
export const formatValue = (value: number | string | null | undefined) =>
  value === null || value === undefined ? "—" : value;

/** 48.5 -> "48.50%", "—" for missing values. */
export const formatPercent = (value: number | null | undefined) =>
  value === null || value === undefined ? "—" : `${value.toFixed(2)}%`;

/** Standing / position: 3 -> "#3", "—" for missing values. */
export const formatStanding = (value: number | null | undefined) =>
  value === null || value === undefined ? "—" : `#${value}`;
