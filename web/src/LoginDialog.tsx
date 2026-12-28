import { useState, type FormEvent } from "react";
import { ApiError, getMe, logIn, signUp, type Me } from "./api";
import { Popup } from "./Popup";

type Props = { onClose: () => void; onLoggedIn: (me: Me) => void };

export function LoginDialog({ onClose, onLoggedIn }: Props) {
  const [isNew, setIsNew] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault(); // or the browser reloads the page
    setSending(true);
    setError("");
    try {
      await (isNew ? signUp : logIn)(username, password);
      // Ask who we are now, which also collects today's coins.
      const me = await getMe();
      if (!me) throw new Error("the login cookie was not kept");
      onLoggedIn(me);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't reach Stretch. Try again.");
      setSending(false);
    }
  }

  // These rules only save a wasted request. The server checks them again,
  // because anyone can skip this page and call the API directly.
  const signUpRules = isNew
    ? { pattern: "[A-Za-z0-9_]{3,20}", title: "3 to 20 letters, numbers or _" }
    : {};

  return (
    <Popup titleId="login-title" onClose={onClose}>
      <form onSubmit={submit}>
        <h2 id="login-title">{isNew ? "Create your account" : "Log in"}</h2>
        {isNew && <p>You get 10 free coins every day to stretch videos you believe in.</p>}

        <label>
          Username
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={20}
            required
            {...signUpRules}
          />
          {isNew && <small>3 to 20 letters, numbers or _</small>}
        </label>

        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            // Tells password managers whether to fill one in or suggest one.
            autoComplete={isNew ? "new-password" : "current-password"}
            minLength={isNew ? 8 : undefined}
            maxLength={128}
            required
          />
          {isNew && <small>At least 8 characters. It can't be reset yet, so save it.</small>}
        </label>

        {error && <p className="error" role="alert">{error}</p>}

        <button className="primary" disabled={sending}>
          {isNew ? "Create account" : "Log in"}
        </button>
        <button
          type="button"
          onClick={() => {
            setIsNew(!isNew);
            setError("");
          }}
        >
          {isNew ? "I already have an account" : "I'm new here"}
        </button>
        <button type="button" onClick={onClose}>
          Close
        </button>
      </form>
    </Popup>
  );
}
