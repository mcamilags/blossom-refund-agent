import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type { DecisionInput } from "./types";

export const useCases = () =>
  useQuery({ queryKey: ["cases"], queryFn: api.listCases, refetchInterval: 5000 });

export const useCase = (id: number | null) =>
  useQuery({
    queryKey: ["case", id],
    queryFn: () => api.getCase(id!),
    enabled: id !== null,
    // While the agent runs, poll so each step shows up as it finishes.
    refetchInterval: (q) => (q.state.data?.run.state === "running" ? 400 : false),
  });

export function useRunCase(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.runCase(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["case", id] });
      void qc.invalidateQueries({ queryKey: ["cases"] });
    },
  });
}

export function useDecide(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: DecisionInput) => api.decide(id, input),
    onSuccess: (data) => {
      qc.setQueryData(["case", id], data);
      void qc.invalidateQueries({ queryKey: ["cases"] });
    },
  });
}
