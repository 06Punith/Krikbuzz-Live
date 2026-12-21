import { QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderOptions } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";

import { AppRoutes } from "../app/AppRoutes";
import { createQueryClient } from "../app/queryClient";

export function renderApp(
  options: { route?: string } & Omit<RenderOptions, "wrapper"> = {},
) {
  const { route = "/", ...renderOptions } = options;
  const queryClient = createQueryClient();
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  }
  return {
    queryClient,
    ...render(<AppRoutes />, { wrapper: Wrapper, ...renderOptions }),
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
