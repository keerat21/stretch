import { useEffect, useState } from "react";
import { getMe, logOut, type Me } from "./api";
import { Feed } from "./Feed";
import { LoginDialog } from "./LoginDialog";
import { UploadDialog } from "./UploadDialog";

export function App() {
  // undefined = still asking the server, null = logged out. Keeping them apart
  // stops "Log in" flashing up for someone who already is.
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [showLogin, setShowLogin] = useState(false);
  const [showUpload, setShowUpload] = useState(false);
  const [posts, setPosts] = useState(0); // videos posted since the page opened

  // The login cookie is hidden from our code on purpose (HttpOnly), so the only
  // way to know who is logged in is to ask the server.
  useEffect(() => {
    getMe()
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  async function handleLogOut() {
    try {
      await logOut();
      setMe(null);
    } catch {
      // Still logged in, so keep showing that. They can press it again.
    }
  }

  return (
    <main className="app">
      {/* A new key makes React start the feed afresh, so a new post shows up. */}
      <Feed key={posts} startTab={posts > 0 ? "new" : "trending"} />

      <div className="account">
        {me && (
          <>
            <span aria-label={`${me.balance} coins in your wallet`}>
              <strong>{me.balance}</strong> {me.balance === 1 ? "coin" : "coins"}
            </span>
            <button onClick={() => setShowUpload(true)}>Post</button>
            <button onClick={handleLogOut}>Log out</button>
          </>
        )}
        {me === null && <button onClick={() => setShowLogin(true)}>Log in</button>}
      </div>

      {showUpload && (
        <UploadDialog
          onClose={() => setShowUpload(false)}
          onPosted={() => {
            setShowUpload(false);
            setPosts(posts + 1);
          }}
        />
      )}

      {showLogin && (
        <LoginDialog
          onClose={() => setShowLogin(false)}
          onLoggedIn={(user) => {
            setMe(user);
            setShowLogin(false);
          }}
        />
      )}
    </main>
  );
}
