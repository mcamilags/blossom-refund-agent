import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type { CaseDetail, DecisionInput } from "./types";

export const useCases = () =>
  useQuery({ queryKey: ["cases"], queryFn: api.listCases, refetchInterval: 5000 });

/** True when the run was going on the last time we looked and has stopped now. */
export const runFinished = (before: CaseDetail | undefined, after: CaseDetail) =>
  before?.run.state === "running" && after.run.state !== "running";

export function useCase(id: number | null) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["case", id],
    queryFn: async () => {
      const before = qc.getQueryData<CaseDetail>(["case", id]);
      const after = await api.getCase(id!);
      // The queue shows "Checking" until it refetches: refresh it now, not in 5 s.
      if (runFinished(before, after)) void qc.invalidateQueries({ queryKey: ["cases"] });
      return after;
    },
    enabled: id !== null,
    // While the agent runs, poll so each step shows up as it finishes.
    refetchInterval: (q) => (q.state.data?.run.state === "running" ? 400 : false),
  });
}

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
