import { useState } from "react";
import type { SaveResult } from "../api/client";
import type { FieldError, Loosening } from "../api/types.gen";

type Attempt = (confirmLoosening: boolean) => Promise<SaveResult>;

/** Runs a save; a loosening waits for confirmation, bad values come back as
 * errors, success calls ``onSaved``. */
export function useSave(onSaved: () => void) {
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<FieldError[]>([]);
  const [pending, setPending] = useState<{
    loosenings: Loosening[];
    attempt: Attempt;
  } | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);

  const finish = (result: SaveResult, attempt: Attempt) => {
    if (result.kind === "saved") {
      setErrors([]);
      setSavedAt(Date.now());
      onSaved();
    } else if (result.kind === "loosening") {
      setPending({ loosenings: result.loosenings, attempt });
    } else {
      setErrors(result.errors);
    }
  };

  const run = async (attempt: Attempt, confirm = false) => {
    setBusy(true);
    setSavedAt(null);
    try {
      finish(await attempt(confirm), attempt);
    } catch (error) {
      setErrors([
        {
          field: "",
          message: error instanceof Error ? error.message : String(error),
        },
      ]);
    } finally {
      setBusy(false);
    }
  };

  return {
    busy,
    errors,
    pending,
    savedAt,
    save: (attempt: Attempt) => run(attempt),
    confirm: () => {
      const current = pending;
      setPending(null);
      if (current) void run(current.attempt, true);
    },
    cancel: () => setPending(null),
  };
}
