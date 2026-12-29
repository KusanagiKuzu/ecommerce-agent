import NumberFlow, { type Format } from "@number-flow/react";

function supportsRolling(format?: Intl.NumberFormatOptions): format is Format | undefined {
  return format?.notation !== "scientific" && format?.notation !== "engineering";
}

type WorkbenchNumberProps = {
  value: number | null | undefined;
  prefix?: string;
  suffix?: string;
  format?: Intl.NumberFormatOptions;
  animate?: boolean;
  className?: string;
  unitKey?: string;
};

export function WorkbenchNumber({
  value, prefix, suffix, format, animate = true, className, unitKey,
}: WorkbenchNumberProps) {
  const classes = `tabular-nums ${className ?? ""}`;
  if (value == null || !Number.isFinite(value)) return <span className={classes}>—</span>;
  if (!animate || !supportsRolling(format)) {
    return <span className={classes}>{prefix}{new Intl.NumberFormat("zh-CN", format).format(value)}{suffix}</span>;
  }
  return (
    <NumberFlow key={unitKey} className={classes} locales="zh-CN"
      value={value} format={format} prefix={prefix} suffix={suffix} />
  );
}
