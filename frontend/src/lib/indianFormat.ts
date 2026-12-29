export function formatIndianNumber(
  num: number,
  options: { decimals?: number; compact?: boolean } = {}
): string {
  const decimals = options.decimals ?? 0;
  const abs = Math.abs(num);

  if (options.compact) {
    if (abs >= 1e7) {
      return `${(Math.round(abs / 1e5) / 100).toFixed(2)} Cr`;
    }
    if (abs >= 1e5) {
      const lakhHundredths = Math.round(abs / 1e3);
      if (lakhHundredths >= 10000) {
        return "1.00 Cr";
      }
      return `${(lakhHundredths / 100).toFixed(2)} L`;
    }
    // Promote to L if rounding below ₹1 L reaches ₹1,00,000.
    const factor = 10 ** decimals;
    if (Math.round(abs * factor) / factor >= 1e5) {
      return "1.00 L";
    }
  }

  return abs.toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}
