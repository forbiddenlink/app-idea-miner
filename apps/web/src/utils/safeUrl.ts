/**
 * Returns the URL only when it is http(s). Post links come from scraped feeds,
 * and React does not stop a `javascript:` link from running when clicked.
 */
export function safeHttpUrl(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const { protocol } = new URL(url);
    return protocol === "http:" || protocol === "https:" ? url : undefined;
  } catch {
    return undefined;
  }
}
