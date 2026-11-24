import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");

document.documentElement.dataset.theme =
  localStorage.getItem("undercover-theme") ?? "system";
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
