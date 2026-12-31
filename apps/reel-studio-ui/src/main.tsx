import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./style.css";

const container = document.getElementById("root");
if (!container) throw new Error("#root is missing from the document");

createRoot(container).render(<App />);
