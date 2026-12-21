import { useQuery } from "@tanstack/react-query";

import { matchesApi } from "../services/matches";

export function useMatches() {
  return useQuery({
    queryKey: ["matches"],
    queryFn: ({ signal }) => matchesApi.list(signal),
    staleTime: 5_000,
    refetchInterval: 15_000,
    retry: 1,
  });
}
