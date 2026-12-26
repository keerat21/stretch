import { useEffect, useRef, useState } from "react";
import type { FeedVideo } from "./api";

type Props = {
  video: FeedVideo;
  active: boolean; // the one on screen
  near: boolean; // on screen, or one swipe away
  muted: boolean;
  onActive: () => void;
  onToggleSound: () => void;
};

export function VideoCard({ video, active, near, muted, onActive, onToggleSound }: Props) {
  const card = useRef<HTMLElement>(null);
  const player = useRef<HTMLVideoElement>(null);
  const [broken, setBroken] = useState(false);

  // An effect should always use the newest onActive, without starting again
  // each time the parent draws and passes a new function.
  const latestOnActive = useRef(onActive);
  useEffect(() => {
    latestOnActive.current = onActive;
  });

  // The browser tells us when most of the card is on screen. That is much
  // cheaper than measuring positions on every scroll event.
  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) latestOnActive.current();
      },
      { threshold: 0.6 },
    );
    observer.observe(card.current!);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (active) play(player.current);
    else player.current?.pause();
  }, [active, broken]);

  function togglePlaying() {
    if (player.current?.paused) play(player.current);
    else player.current?.pause();
  }

  return (
    <article className="card" ref={card}>
      {broken ? (
        // Usually Cloudinary is still preparing a video that was just posted.
        <div className="message">
          <p>This video isn't ready yet.</p>
          <button className="retry" onClick={() => setBroken(false)}>
            Try again
          </button>
        </div>
      ) : (
        <>
          <video
            ref={player}
            src={video.playback_url}
            muted={muted}
            loop
            playsInline // or iPhones open their own full-screen player
            preload={near ? "auto" : "none"}
            onError={() => setBroken(true)}
          />
          <button className="tap" aria-label="Play or pause" onClick={togglePlaying} />
        </>
      )}

      <div className="details">
        <div className="words">
          <h2>{video.title}</h2>
          <p>@{video.creator}</p>
          <p className="coins">
            <strong>{video.coins_this_week}</strong>{" "}
            {video.coins_this_week === 1 ? "coin" : "coins"} this week
          </p>
        </div>
        <div className="actions">
          <button onClick={onToggleSound}>{muted ? "Unmute" : "Mute"}</button>
          {/* YOUR TURN: the stretch button goes here. */}
        </div>
      </div>
    </article>
  );
}

function play(player: HTMLVideoElement | null) {
  // The browser may refuse, for example in low power mode. The viewer can still tap.
  player?.play().catch(() => {});
}
