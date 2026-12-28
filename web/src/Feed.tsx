import { useEffect, useState } from "react";
import { getFeed, type FeedVideo, type Tab } from "./api";
import { VideoCard } from "./VideoCard";

const TABS: { id: Tab; label: string }[] = [
  { id: "trending", label: "Trending" },
  { id: "new", label: "New" },
];

export function Feed({ startTab = "trending" }: { startTab?: Tab }) {
  const [tab, setTab] = useState<Tab>(startTab);
  const [videos, setVideos] = useState<FeedVideo[] | null>(null); // null = loading
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [activeIndex, setActiveIndex] = useState(0);
  // Browsers only autoplay silent videos, so start muted. Kept here, not in each
  // card, so turning sound on once applies to every video.
  const [muted, setMuted] = useState(true);

  useEffect(() => {
    // If the tab changes before the reply arrives, cancel the old request.
    // Otherwise a slow Trending reply could overwrite the New tab.
    const request = new AbortController();
    setVideos(null);
    setFailed(false);
    setActiveIndex(0);
    getFeed(tab, request.signal)
      .then(setVideos)
      .catch(() => {
        if (!request.signal.aborted) setFailed(true);
      });
    return () => request.abort();
  }, [tab, attempt]);

  return (
    <section className="feed">
      <nav className="tabs" aria-label="Feed">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            aria-current={tab === id ? "page" : undefined}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </nav>

      {failed ? (
        <div className="message" role="alert">
          <p>The feed didn't load.</p>
          <button className="retry" onClick={() => setAttempt(attempt + 1)}>
            Try again
          </button>
        </div>
      ) : videos === null ? (
        <p className="message">Loading videos</p>
      ) : videos.length === 0 ? (
        <p className="message">No videos yet.</p>
      ) : (
        <div className="reel">
          {videos.map((video, index) => (
            <VideoCard
              key={video.id}
              video={video}
              active={index === activeIndex}
              // Only fetch this video and its neighbours, to save phone data.
              near={Math.abs(index - activeIndex) <= 1}
              muted={muted}
              onActive={() => setActiveIndex(index)}
              onToggleSound={() => setMuted(!muted)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
