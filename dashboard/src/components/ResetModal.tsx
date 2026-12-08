import "../styles/resets.css";
import { useCallback, useEffect, useState } from "react";
import { History, MessagesSquare, RotateCcw, Users } from "lucide-react";
import { api } from "../api";
import type { ResetCourse, ResetEarlier, ResetOverview, ResetStudent, Student } from "../types";
import { useLang } from "../i18n";
import { Button, EmptyState, Loading, Modal, Notice, Time, useConfirm, useToast } from "./ui";
import { ChatViewModal } from "./ChatViewModal";
import { textDir } from "../lib/textDir";

/** The reset dialog (backend/resets.py): one student, or the whole class,
 *  starts the exercise from scratch at the next sign-in. Their earlier work
 *  stays on the server for the lecturer: listed at the bottom, each chat a
 *  click away. Opened from the class page's heading and from the exercise's
 *  card in the Exercises tab. */
export function ResetModal({ exerciseId, title, onClose, onDone }: {
  exerciseId: string;
  title: string;
  onClose: () => void;
  /** After a reset: the page's lists of students change. */
  onDone?: () => void;
}) {
  const { t } = useLang();
  const toast = useToast();
  const confirm = useConfirm();
  const [view, setView] = useState<ResetOverview | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [viewing, setViewing] = useState<ResetEarlier | null>(null);

  const load = useCallback(
    () => api.resetOverview(exerciseId).then((v) => { setView(v); setError(null); }).catch(setError),
    [exerciseId],
  );
  useEffect(() => { load(); }, [load]);

  const className = (c: ResetCourse) => (c.course_id ? c.name || c.course_id : t("rsNoCourse"));

  const run = async (key: string, act: () => Promise<string>) => {
    setBusy(key);
    try {
      toast.success(await act());
      onDone?.();
      await load();
    } catch (e) {
      toast.error(t("rsFailed"), e);
    } finally {
      setBusy(null);
    }
  };

  const resetOne = async (s: ResetStudent) => {
    if (!(await confirm({
      title: t("rsOneTitle", { name: s.username }),
      body: t("rsOneBody", { name: s.username }),
      confirmLabel: t("rsOneBtn"),
      danger: true,
    }))) return;
    await run(`user:${s.user_id}`, async () => {
      await api.resetStudents(exerciseId, { user_ids: [s.user_id] });
      return t("rsOneDone", { name: s.username });
    });
  };

  const resetClass = async (c: ResetCourse) => {
    if (!(await confirm({
      title: t("rsClassTitle", { who: className(c) }),
      body: (
        <>
          <p>{t("rsClassBody", { k: c.students.length })}</p>
          {view?.paced && <p className="u-mt-8">{t("rsClassPacedBody")}</p>}
        </>
      ),
      confirmLabel: t("rsClassBtn"),
      danger: true,
    }))) return;
    await run(`class:${c.course_id}`, async () => {
      const r = await api.resetClass(exerciseId, c.course_id);
      return t("rsClassDone", { n: r.students });
    });
  };

  const stepOf = (s: ResetStudent) => {
    if (!view?.steps || s.step == null) return null;
    return s.step > view.steps ? t("rsFinished") : t("rsStep", { n: s.step, total: view.steps });
  };

  // The chat view takes a student card; an old session has no live data.
  const asStudent = (e: ResetEarlier): Student => ({
    session_id: e.session_id, username: e.username, exercise: e.exercise, variant: e.variant, mode: e.mode,
    started_at: e.started_at, last_active_at: e.last_active_at, probe_count: 0,
    focus_alerts: 0, last_focus_kind: null, last_focus_at: null, away: false,
  });

  const nobody = !!view && view.courses.every((c) => c.students.length === 0);

  return (
    <>
      <Modal onClose={onClose} size="lg" title={t("rsTitle", { title })}
             footer={<Button onClick={onClose}>{t("close")}</Button>}>
        <Notice tone="info">{t("rsIntro")}</Notice>
        {error != null && !view && <Notice tone="danger" className="u-mt-12">{t("rsFailed")}</Notice>}
        {!view && error == null && <Loading />}
        {nobody && (
          <EmptyState icon={<Users />} title={t("rsNothingTitle")}>{t("rsNothing")}</EmptyState>
        )}
        {view?.courses.filter((c) => c.students.length > 0).map((c) => (
          <section key={c.course_id} className="vc-resets-class" aria-label={className(c)}>
            <div className="vc-resets-class__head">
              <h3 className="u-md" dir={textDir(className(c))}>{className(c)}</h3>
              <span className="vc-badge"><Users aria-hidden="true" />{c.students.length}</span>
              <Button className="u-push" size="sm" variant="danger-soft" icon={<RotateCcw />}
                      busy={busy === `class:${c.course_id}`} disabled={busy !== null}
                      onClick={() => resetClass(c)}>
                {t("rsClassBtn")}
              </Button>
            </div>
            <ul className="vc-resets-list">
              {c.students.map((s) => (
                <li key={s.session_id} className="vc-resets-row">
                  <span className="vc-resets-row__name" dir={textDir(s.username)}>{s.username}</span>
                  {stepOf(s) && <span className="vc-badge">{stepOf(s)}</span>}
                  <span className="u-muted u-sm">{t("rsLastActive")}: <Time value={s.last_active_at} /></span>
                  <Button className="u-push" size="sm" variant="quiet" icon={<RotateCcw />}
                          aria-label={t("rsStudentAria", { name: s.username })}
                          busy={busy === `user:${s.user_id}`} disabled={busy !== null}
                          onClick={() => resetOne(s)}>
                    {t("rsStudentBtn")}
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        ))}
        {view && (
          <section className="vc-resets-class vc-resets-earlier" aria-labelledby="vc-resets-earlier">
            <div className="vc-resets-class__head">
              <h3 className="u-md" id="vc-resets-earlier"><History aria-hidden="true" /> {t("rsEarlier")}</h3>
            </div>
            <p className="u-muted u-sm">{view.earlier.length ? t("rsEarlierHint") : t("rsEarlierNone")}</p>
            {view.earlier.length > 0 && (
              <ul className="vc-resets-list">
                {view.earlier.map((e) => (
                  <li key={e.session_id} className="vc-resets-row">
                    <span className="vc-resets-row__name" dir={textDir(e.username)}>{e.username}</span>
                    {e.course_id && <span className="vc-badge" dir={textDir(e.course_name)}>{e.course_name || e.course_id}</span>}
                    <span className="u-muted u-sm">
                      {t("rsStarted")}: <Time value={e.started_at} mode="full" /> · {t("rsResetAt")}: <Time value={e.reset_at} mode="full" />
                      {e.reset_by && <> {t("rsResetBy", { who: e.reset_by })}</>}
                    </span>
                    <Button className="u-push" size="sm" variant="quiet" icon={<MessagesSquare />}
                            onClick={() => setViewing(e)}>
                      {t("viewChat")}
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
      </Modal>
      {viewing && <ChatViewModal student={asStudent(viewing)} onClose={() => setViewing(null)} />}
    </>
  );
}
