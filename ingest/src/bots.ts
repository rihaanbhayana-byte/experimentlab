/**
 * Coarse bot filter on the User-Agent header. Real browsers always send a UA; crawlers,
 * link previewers, uptime checkers and scripted HTTP clients are dropped. This is a first
 * line of defence, not a guarantee: analysis-side checks (SRM) still apply.
 */
const BOT_PATTERN =
  /bot|crawl|spider|slurp|headless|lighthouse|pagespeed|preview|facebookexternalhit|embedly|curl\/|wget\/|python-requests|python-urllib|httpclient|okhttp|go-http-client|java\/|uptime|monitor/i;

export function isBot(userAgent: string | null): boolean {
  if (!userAgent || userAgent.trim() === "") return true;
  return BOT_PATTERN.test(userAgent);
}
