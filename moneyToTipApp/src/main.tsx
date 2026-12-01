import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { HashRouter } from "react-router-dom";
import "virtual:pwa-register";
import App from "./App";
import AndroidBackHandler from "./components/AndroidBackHandler";
import { queryClient } from "./api/queryClient";
import "./styles/global.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <HashRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <AndroidBackHandler />
        <App />
      </HashRouter>
    </QueryClientProvider>
  </StrictMode>,
);
