import { useEffect, useState } from "react";
import { api } from "../api";
import type { SwitchId, SwitchesView } from "../types";
import { useLang } from "../i18n";
import { Button, Loading, Notice, Switch, Time, useToast } from "../components/ui";

/** The switches for what students get (backend/switches.py): each change that came
 *  from the students' survey, on or off, so a class can be taught with it and without it. */
export function SwitchSettings() {
  const { t } = useLang();
  const toast = useToast();
  const [view, setView] = useState<SwitchesView | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<SwitchId | "all" | null>(null);

  const load = () => {
    setFailed(false);
    api.switches().then(setView).catch(() => setFailed(true));
  };
  useEffect(load, []);

  const change = async (changes: Partial<Record<SwitchId, boolean>>, what: SwitchId | "all") => {
    setBusy(what);
    try {
      setView(await api.setSwitches(changes));
    } catch (e) {
      toast.error(t("swSaveFailed"), e);
    } finally {
      setBusy(null);
    }
  };
  const all = (on: boolean) =>
    change(Object.fromEntries((view?.switches ?? []).map((s) => [s.id, on])) as Record<SwitchId, boolean>, "all");

  return (
    <>
      <div className="vc-section__head">
        <h3>{t("swTitle")}</h3>
        {view && (
          <div className="vc-section__actions">
            <Button size="sm" variant="quiet" disabled={!!busy || view.switches.every((s) => s.on)} onClick={() => all(true)}>
              {t("swAllOn")}
            </Button>
            <Button size="sm" variant="quiet" disabled={!!busy || !view.switches.some((s) => s.on)} onClick={() => all(false)}>
              {t("swAllOff")}
            </Button>
          </div>
        )}
      </div>
      <p className="vc-hint u-mb-12">{t("swHint")}</p>
      {failed ? (
        <Notice tone="warning" action={<Button size="sm" onClick={load}>{t("retry")}</Button>}>{t("swLoadFailed")}</Notice>
      ) : !view ? <Loading /> : (
        <ul className="vc-switches">
          {view.switches.map((s) => (
            <li key={s.id}>
              <Switch checked={s.on} disabled={!!busy} label={t(`sw_${s.id}`)} onChange={(v) => change({ [s.id]: v }, s.id)}>
                <strong>{t(`sw_${s.id}`)}</strong>
              </Switch>
              <p className="vc-hint">
                {t(`sw_${s.id}_hint`)}
                {s.id === "explain_simply" && view.explain_uses.times > 0
                  && ` ${t("swExplainUses", { n: view.explain_uses.times, s: view.explain_uses.students })}`}
                {!s.in_exams && ` ${t("swNotInExams")}.`}
                {s.on && s.since && <> · {t("swSince")} <Time value={s.since} /></>}
              </p>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
