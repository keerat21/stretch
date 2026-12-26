import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Feed } from "./Feed";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Feed />
  </StrictMode>,
);
