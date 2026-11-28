import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUpCircle, CheckCircle2, ShieldAlert, X } from "lucide-react";
import { api, applyUpdate, type UpdateStatus } from "../api";
import { useLang } from "../i18n";
import { Button, useConfirm, useToast } from "../components/ui";

// A new version: a strip at the top of the dashboard (backend/updates.py).
// "After class" hides it for three hours, "Not now" until the next version (a
// security update comes back after a day). After an update the page reloads, so
// the new version's dashboard loads too, and says how the update went.
const SNOOZE_KEY = "reins.updateSnooze";
const SEEN_KEY = "reins.updateSeen";
const POLL_MS = 30 * 60 * 1000;

function read(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}
function write(key: string, value: string): void {
  try { localStorage.setItem(key, value); } catch { /* private window: the banner just comes back */ }
}

function snoozed(version: string): boolean {
  try {
    const s = JSON.parse(read(SNOOZE_KEY) || "null") as { version: string; until: number } | null;
    return !!s && s.version === version && Date.now() < s.until;
  } catch {
    return false;
  }
}

export function UpdateBanner() {
  const { t, lang } = useLang();
  const confirm = useConfirm();
  const toast = useToast();
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [hidden, setHidden] = useState(false);
  const [working, setWorking] = useState<string | null>(null); // the version being installed
  const [busy, setBusy] = useState(false);
  const from = useRef<string | null>(null);

  const load = useCallback(() => {
    api.updates().then(setStatus).catch(() => { /* offline or signed out: try again later */ });
  }, []);
  useEffect(() => {
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  // While the server restarts: wait for the new version, then reload the page.
  useEffect(() => {
    if (!working) return;
    const id = window.setInterval(() => {
      api.updates().then((s) => {
        const last = s.last;
        if (s.current === working || (last && last.to === working && ["rolled-back", "failed"].includes(last.state))) {
          window.location.reload();
        }
      }).catch(() => { /* still restarting */ });
    }, 3000);
    return () => window.clearInterval(id);
  }, [working]);

  if (!status) return null;
  const last = status.last;

  // How the last update went, once, after the reload.
  if (last && last.at && read(SEEN_KEY) !== String(last.at) && ["ok", "rolled-back", "failed"].includes(last.state)) {
    const ok = last.state === "ok";
    const text = ok ? t("updDone", { v: last.to })
      : last.state === "rolled-back" ? t("updRolledBack", { to: last.to, from: last.from })
      : t("updFailed", { to: last.to, from: last.from });
    return (
      <div className={`vc-update ${ok ? "vc-update--done" : "vc-update--warn"}`} role="status">
        {ok ? <CheckCircle2 /> : <ShieldAlert />}
        <span className="vc-update__text">{text}</span>
        <button type="button" className="vc-update__close" aria-label={t("close")}
                onClick={() => { write(SEEN_KEY, String(last.at)); setStatus({ ...status, last: null }); }}>
          <X size={16} />
        </button>
      </div>
    );
  }

  const latest = status.latest;
  if (working) {
    return <div className="vc-update" role="status"><ArrowUpCircle /><span className="vc-update__text">
      {t("updWorking", { v: working })}</span></div>;
  }
  if (!status.available || !latest || hidden || snoozed(latest.version)) return null;

  const notes = (lang === "he" ? latest.notes.he : latest.notes.en) || [];
  const snooze = (ms: number) => {
    write(SNOOZE_KEY, JSON.stringify({ version: latest.version, until: Date.now() + ms }));
    setHidden(true);
  };
  const dismiss = () => snooze(latest.security ? 24 * 3600 * 1000 : 365 * 24 * 3600 * 1000);

  const update = async (force: boolean) => {
    setBusy(true);
    try {
      const r = await applyUpdate(force);
      if (r.ok) {
        from.current = status.current;
        setWorking(r.to);
        return;
      }
      const why = r.refusal;
      if (why.reason === "class_active" && !force) {
        const yes = await confirm({
          title: t("updClassTitle"),
          body: t("updClassBody", { n: why.messages ?? 0, m: why.minutes ?? 10 }),
          confirmLabel: t("updClassConfirm"),
          danger: true,
        });
        if (yes) await update(true);
        return;
      }
      toast.error(t("updError"), new Error(why.message));
    } catch (e) {
      toast.error(t("updError"), e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`vc-update ${latest.security ? "vc-update--security" : ""}`} role="status">
      {latest.security ? <ShieldAlert /> : <ArrowUpCircle />}
      <div className="vc-update__text">
        <strong>{t(latest.security ? "updSecurity" : "updAvailable", { v: latest.version })}</strong>
        {notes.length > 0 && <span className="vc-update__notes"> {notes.join(" ")}</span>}
        {status.why_not === "git" && <span className="vc-update__notes"> {t("updGit")}</span>}
        {status.why_not === "launcher" && <span className="vc-update__notes"> {t("updLauncher")}</span>}
      </div>
      <div className="vc-update__actions">
        {status.can_apply && (
          <>
            <Button size="sm" variant="primary" busy={busy} onClick={() => update(false)}>{t("updNow")}</Button>
            <Button size="sm" onClick={() => snooze(3 * 3600 * 1000)}>{t("updLater")}</Button>
          </>
        )}
        <Button size="sm" variant="quiet" onClick={dismiss}>{t("updDismiss")}</Button>
      </div>
    </div>
  );
}

/** The settings' "Check for updates": ask GitHub now. */
export function UpdateCheck() {
  const { t } = useLang();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const s = await api.checkUpdates();
      if (!s.enabled) toast.info(t("updOff"));
      else if (s.available && s.latest) toast.info(t("updAvailable", { v: s.latest.version }));
      else if (s.error) toast.error(t("updCheckFailed"), new Error(s.error));
      else toast.success(t("updLatest"));
    } catch (e) {
      toast.error(t("updCheckFailed"), e);
    } finally {
      setBusy(false);
    }
  };
  return <Button size="sm" busy={busy} onClick={run}>{t("updCheck")}</Button>;
}
