import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Feed } from "./Feed";

const video = (id: number, title: string) => ({
  id,
  title,
  creator: "maker",
  playback_url: `https://example.com/${id}.mp4`,
  coins_this_week: 7,
  coins_total: 20,
});
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

const fetchMock = vi.fn<(url: string, options: { signal: AbortSignal }) => Promise<Response>>();
let scrollTo: ((visible: boolean) => void)[]; // one per card, to fake scrolling to it

beforeEach(() => {
  // The test browser has no layout and no video player, so stand in for both.
  scrollTo = [];
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("IntersectionObserver", class {
    constructor(callback: (entries: { isIntersecting: boolean }[]) => void) {
      scrollTo.push((visible) => callback([{ isIntersecting: visible }]));
    }
    observe() {}
    disconnect() {}
  });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockReturnValue();
});

afterEach(() => {
  cleanup();
  fetchMock.mockReset();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("shows trending videos first", async () => {
  fetchMock.mockResolvedValue(reply([video(1, "My robot")]));
  render(<Feed />);
  expect(await screen.findByText("My robot")).toBeTruthy();
  expect(screen.getByText("@maker")).toBeTruthy();
  expect(fetchMock.mock.calls[0][0]).toBe("/api/feed?tab=trending");
});

test("a slow trending reply cannot overwrite the New tab", async () => {
  let finishTrending!: (r: Response) => void;
  fetchMock.mockImplementation((url, { signal }) =>
    url.endsWith("new")
      ? Promise.resolve(reply([video(2, "Fresh")]))
      : new Promise((resolve, reject) => {
          finishTrending = resolve;
          signal.addEventListener("abort", () => reject(new Error("aborted")));
        }),
  );
  render(<Feed />);
  fireEvent.click(screen.getByText("New"));
  await screen.findByText("Fresh");
  finishTrending(reply([video(1, "Old")]));
  await new Promise((r) => setTimeout(r, 20));
  expect(screen.queryByText("Old")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a failed feed can be tried again", async () => {
  fetchMock.mockResolvedValueOnce(reply({}, 500));
  fetchMock.mockResolvedValueOnce(reply([video(1, "My robot")]));
  render(<Feed />);
  await screen.findByRole("alert");
  fireEvent.click(screen.getByText("Try again"));
  expect(await screen.findByText("My robot")).toBeTruthy();
});

test("an empty feed says so", async () => {
  fetchMock.mockResolvedValue(reply([]));
  render(<Feed />);
  expect(await screen.findByText("No videos yet.")).toBeTruthy();
});

test("only loads the video on screen and its neighbours", async () => {
  fetchMock.mockResolvedValue(reply([1, 2, 3, 4].map((id) => video(id, `Video ${id}`))));
  const { container } = render(<Feed />);
  await screen.findByText("Video 1");
  const preloads = () =>
    [...container.querySelectorAll("video")].map((v) => v.getAttribute("preload"));
  expect(preloads()).toEqual(["auto", "auto", "none", "none"]);
  act(() => scrollTo[2](true));
  expect(preloads()).toEqual(["none", "auto", "auto", "auto"]);
});

test("a video that is not ready can be tried again", async () => {
  fetchMock.mockResolvedValue(reply([video(1, "My robot")]));
  const { container } = render(<Feed />);
  await screen.findByText("My robot");
  fireEvent.error(container.querySelector("video")!);
  expect(container.querySelector("video")).toBeNull();
  fireEvent.click(screen.getByText("Try again"));
  expect(container.querySelector("video")).toBeTruthy();
});
