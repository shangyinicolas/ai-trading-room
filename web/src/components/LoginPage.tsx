import { LineChart } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n";

interface Props {
  onLoggedIn: () => void;
}

export function LoginPage({ onLoggedIn }: Props) {
  const { t } = useI18n();
  const [password, setPassword] = useState("");
  const [error, setError] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await api.login(password);
      onLoggedIn();
    } catch {
      setError(true);
    }
  };

  return (
    <main className="relative flex h-full items-center justify-center p-4">
      <form
        onSubmit={submit}
        className="rise w-full max-w-sm space-y-4 rounded-2xl border border-line bg-surface p-7 shadow-card"
      >
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/15 text-accent">
            <LineChart size={20} />
          </span>
          <div>
            <h1 className="text-lg font-semibold text-fg">{t("appName")}</h1>
            <p className="text-xs text-subtle">{t("appTagline")}</p>
          </div>
        </div>
        <input
          type="password"
          autoComplete="current-password"
          className="w-full rounded-lg border border-line bg-surface-2 px-3 py-2.5 text-sm text-fg outline-none placeholder:text-subtle focus:border-accent"
          placeholder={t("password")}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {error && <p className="text-sm text-down">{t("loginFailed")}</p>}
        <button
          type="submit"
          className="w-full rounded-lg bg-accent py-2.5 text-sm font-semibold text-accent-fg transition-colors hover:bg-accent-strong"
        >
          {t("logIn")}
        </button>
      </form>
    </main>
  );
}
