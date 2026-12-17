const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

const cents = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumSignificantDigits: 2,
});

/** A model bill: $0.0047, $0.12. Two significant digits, since it's often under a cent. */
export const tinyMoney = (n: number) => cents.format(n);

/** $35.00, −$60.00, +$1,400.00 */
export const money = (n: number, signed = false) =>
  (signed ? (n < 0 ? "−" : "+") : n < 0 ? "−" : "") + usd.format(Math.abs(n));

/** Sep 14 */
export const day = (iso: string) =>
  new Date(iso.length === 10 ? iso + "T12:00:00" : iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });

/** Sep 15, 8:12 AM */
export const when = (iso: string) =>
  new Date(iso).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

export const firstName = (name: string) => name.split(" ")[0];
