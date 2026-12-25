import { createRoot } from "react-dom/client";
import { App } from "./App";
import { connect } from "./api";
import "./index.css";

const root = createRoot(document.getElementById("root")!);
if (import.meta.env.DEV && location.search.includes("fixture")) {
  const { loadFixture } = await import("./fixture"); // sample data for checking the design without a backend
  loadFixture(new URLSearchParams(location.search).get("fixture") ?? "");
} else void connect();
root.render(<App />);
