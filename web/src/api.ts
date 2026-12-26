// Every call to our server goes through this file.

export type Tab = "trending" | "new";

// Matches FeedVideo in app.py. If one changes, change the other.
export type FeedVideo = {
  id: number;
  title: string;
  creator: string;
  playback_url: string;
  coins_this_week: number;
  coins_total: number;
};

export async function getFeed(tab: Tab, signal: AbortSignal): Promise<FeedVideo[]> {
  const response = await fetch(`/api/feed?tab=${tab}`, { signal });
  // fetch only fails by itself when there is no connection, not on a 500.
  if (!response.ok) throw new Error(`the feed answered ${response.status}`);
  return response.json();
}
