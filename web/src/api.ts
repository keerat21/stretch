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

export type Me = { id: number; username: string; balance: number };

/** The server refused, and `message` is fit to show the user. */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function post(path: string, body?: object): Promise<Response> {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) {
    // Our own errors have a sentence in `detail`. FastAPI's 422 has a list, and
    // a crash may have no JSON at all, so fall back to something readable.
    const { detail } = await response.json().catch(() => ({ detail: null }));
    const message = typeof detail === "string" ? detail : "Something went wrong. Try again.";
    throw new ApiError(response.status, message);
  }
  return response;
}

/** Who is logged in, or null if nobody is. Also collects today's free coins. */
export async function getMe(): Promise<Me | null> {
  const response = await fetch("/api/me");
  if (response.status === 401) return null;
  if (!response.ok) throw new Error(`/me answered ${response.status}`);
  return response.json();
}

export async function signUp(username: string, password: string): Promise<void> {
  await post("/signup", { username, password });
}

export async function logIn(username: string, password: string): Promise<void> {
  await post("/login", { username, password });
}

export async function logOut(): Promise<void> {
  await post("/logout");
}

// Matches UploadPermission in app.py.
type UploadPermission = { url: string; fields: Record<string, string> };

/** Cloudinary's signed proof that the file arrived. */
export type Receipt = { public_id: string; version: number; signature: string };

/** Send a file straight to Cloudinary. `onProgress` gets a number from 0 to 1. */
export async function uploadFile(
  file: File,
  onProgress: (done: number) => void,
  signal: AbortSignal,
): Promise<Receipt> {
  const permission: UploadPermission = await (await post("/uploads")).json();
  const form = new FormData();
  for (const [name, value] of Object.entries(permission.fields)) form.append(name, value);
  form.append("file", file);

  // XMLHttpRequest is older than fetch, but fetch cannot report upload progress
  // in every browser.
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    request.onload = () => {
      const reply = readJson(request.responseText);
      if (request.status === 200) resolve(reply);
      // A 400 is about the file itself (too big, not a video), so it helps the
      // user. Other errors are about our setup, so keep those general.
      else if (request.status === 400 && reply?.error?.message)
        reject(new ApiError(400, reply.error.message));
      else reject(new ApiError(request.status, "The upload failed. Try again."));
    };
    request.onerror = () => reject(new Error("no connection"));
    request.onabort = () => reject(new Error("cancelled"));
    signal.addEventListener("abort", () => request.abort());
    if (signal.aborted) return reject(new Error("cancelled"));
    request.open("POST", permission.url);
    request.send(form);
  });
}

function readJson(text: string) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

export async function postVideo(title: string, receipt: Receipt): Promise<void> {
  const { public_id, version, signature } = receipt;
  await post("/videos", { title, public_id, version, signature });
}
