import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, postVideo, uploadFile, type Receipt } from "./api";
import { Popup } from "./Popup";

type Props = { onClose: () => void; onPosted: () => void };

export function UploadDialog({ onClose, onPosted }: Props) {
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null); // null = not sending
  const [error, setError] = useState("");
  // Kept after the file arrives, so if only the last step fails, trying again
  // does not send the whole video a second time.
  const receipt = useRef<Receipt | null>(null);
  const upload = useRef<AbortController | null>(null);

  // Closing the popup removes it, which stops an unfinished upload.
  useEffect(() => () => upload.current?.abort(), []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    const controller = new AbortController();
    upload.current = controller;
    setError("");
    setProgress(receipt.current ? 1 : 0);
    try {
      receipt.current ??= await uploadFile(file, setProgress, controller.signal);
      if (controller.signal.aborted) return; // closed at the last moment: do not post
      await postVideo(title, receipt.current);
      onPosted();
    } catch (e) {
      if (controller.signal.aborted) return;
      setError(e instanceof ApiError ? e.message : "The connection dropped. Try again.");
      setProgress(null);
    }
  }

  const sending = progress !== null;
  const percent = Math.round((progress ?? 0) * 100);

  return (
    <Popup titleId="upload-title" onClose={onClose}>
      <form onSubmit={submit}>
        <h2 id="upload-title">Post a video</h2>

        <label>
          Video
          <input
            type="file"
            accept="video/mp4,video/quicktime,video/webm"
            disabled={sending}
            required
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              receipt.current = null; // the old receipt is for the old file
              setError("");
            }}
          />
          <small>MP4, MOV or WebM. Viewers see the first 60 seconds.</small>
        </label>

        <label>
          Title
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={100}
            pattern=".*\S.*"
            title="Write a title"
            disabled={sending}
            required
          />
        </label>

        {sending && (
          <label>
            {percent < 100 ? `Uploading ${percent}%` : "Finishing"}
            <progress value={percent} max={100} />
          </label>
        )}
        {error && <p className="error" role="alert">{error}</p>}

        <button className="primary" disabled={sending}>Post video</button>
        <button type="button" onClick={onClose}>{sending ? "Cancel upload" : "Close"}</button>
      </form>
    </Popup>
  );
}
