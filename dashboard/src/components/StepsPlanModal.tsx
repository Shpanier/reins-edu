import { Fragment, useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { Pencil, RotateCcw, SkipForward, Trash2 } from "lucide-react";
import { api } from "../api";
import type {
  IfRemoved, PlanCourse, PlanGrading, PlanImpact, PlanMode, PlanStep, PlanView, PlanWho, PointsMode,
} from "../types";
import { useLang, type StringKey } from "../i18n";
import { Button, Check, FormField, Input, Loading, Modal, Notice, Select, useToast } from "./ui";

/** Who the dialog opens on: a class (the pacing panel), or one student (their card or row). */
export interface PlanTarget {
  courseId?: string;
  student?: { session_id: string; username: string };
}

type Who = "class" | "one" | "chosen";
type DepsChoice = "also" | "skip" | "keep";

const IF_OUT: Record<IfRemoved, { key: StringKey; tone: string }> = {
  remove: { key: "spIfRemove", tone: "" },
  send_result: { key: "spIfSend", tone: "vc-badge--info" },
  core: { key: "spIfCore", tone: "vc-badge--warning" },
};
const POINTS: { mode: PointsMode; key: StringKey }[] = [
  { mode: "rescale", key: "spPtsRescale" },
  { mode: "zero", key: "spPtsZero" },
  { mode: "full", key: "spPtsFull" },
];

/** Taking steps out of a lab or an exam on the fly (backend/plans.py): for the
 *  whole class, one student or chosen students, a step is removed (it disappears)
 *  or skipped (each student gets its result on reaching it), or put back. Taking
 *  one out shows the steps that need it first, and asks how the points count.
 *  Each step's dependencies can be edited into the exercise. */
export function StepsPlanModal({ exerciseId, target, onClose, onChanged }: {
  exerciseId: string;
  target: PlanTarget;
  onClose: () => void;
  onChanged?: () => void;
}) {
  const { t } = useLang();
  const toast = useToast();
  const whoId = useId();
  const [view, setView] = useState<PlanView | null>(null);
  const [failed, setFailed] = useState(false);
  const [who, setWho] = useState<Who>(target.student ? "one" : "class");
  const [courseId, setCourseId] = useState<string | null>(target.courseId ?? null);
  const [userId, setUserId] = useState<number | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  // Taking a step out: which, how, its impact, and the lecturer's two choices.
  const [action, setAction] = useState<{ n: number; mode: PlanMode } | null>(null);
  const [impact, setImpact] = useState<PlanImpact | null>(null);
  const [deps, setDeps] = useState<DepsChoice | null>(null);
  const [points, setPoints] = useState<PointsMode | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);

  const load = useCallback(() => api.plan(exerciseId).then((v) => {
    setView(v);
    setFailed(false);
    // The class and the student the dialog opened on (the first time only).
    setCourseId((cur) => {
      if (cur !== null) return cur;
      const mine = target.student
        ? v.courses.find((c) => c.students.some((s) => s.session_id === target.student?.session_id))
        : undefined;
      return mine?.course_id ?? v.courses[0]?.course_id ?? "";
    });
    setUserId((cur) => cur ?? v.courses.flatMap((c) => c.students)
      .find((s) => s.session_id === target.student?.session_id)?.user_id ?? null);
  }).catch(() => setFailed(true)), [exerciseId, target.student]);
  useEffect(() => { load(); }, [load]);

  const course: PlanCourse | null = view?.courses.find((c) => c.course_id === courseId) ?? null;
  const students = course?.students ?? [];
  const one = students.find((s) => s.user_id === userId) ?? null;
  const scope: PlanWho | null = who === "class" ? { course_id: courseId ?? "" }
    : who === "one" ? (one ? { user_ids: [one.user_id] } : null)
    : chosen.size ? { user_ids: [...chosen] } : null;
  const grading: PlanGrading | null = who === "class" ? course?.grading ?? null : who === "one" ? one?.grading ?? null : null;

  /** How step n stands for the chosen scope: in, removed, skipped, or out for some of the chosen. */
  const stateOf = (n: number): { mode: PlanMode | null; some?: number } => {
    if (who === "class") return { mode: course?.out[n]?.mode ?? null };
    if (who === "one") return { mode: (one?.out[n] as PlanMode | undefined) ?? null };
    const picked = students.filter((s) => chosen.has(s.user_id));
    const out = picked.filter((s) => s.out[n]);
    if (!out.length) return { mode: null };
    return out.length === picked.length ? { mode: out[0].out[n] as PlanMode } : { mode: null, some: out.length };
  };

  const begin = async (n: number, mode: PlanMode) => {
    setAction({ n, mode });
    setImpact(null);
    setDeps(null);
    setPoints(null);
    try {
      setImpact(await api.planImpact(exerciseId, [n]));
    } catch (e) {
      toast.error(t("spFailed"), e);
      setAction(null);
    }
  };

  const needsDepsChoice = !!action && action.mode === "removed" && !!impact && impact.dependents.length > 0;
  const ready = !!action && !!impact && !!scope && points !== null && (!needsDepsChoice || deps !== null);

  const apply = async () => {
    if (!ready || !action || !impact || !scope || points === null) return;
    const mode: PlanMode = action.mode === "skipped" || deps === "skip" ? "skipped" : "removed";
    const stepsOut = deps === "also" ? [action.n, ...impact.dependents.map((d) => d.n)] : [action.n];
    setBusy(true);
    try {
      const r = await api.takeOut(exerciseId, { ...scope, steps: stepsOut, mode, points_mode: points });
      toast.success(t("spDone", { moved: r.moved, sent: r.results_sent }));
      setAction(null);
      await load();
      onChanged?.();
    } catch (e) {
      toast.error(t("spFailed"), e);
    } finally {
      setBusy(false);
    }
  };

  const putBack = async (n: number) => {
    if (!scope) return;
    setBusy(true);
    try {
      await api.putBack(exerciseId, { ...scope, steps: [n] });
      toast.success(t("spRestored"));
      await load();
      onChanged?.();
    } catch (e) {
      toast.error(t("spFailed"), e);
    } finally {
      setBusy(false);
    }
  };

  const label = (n: number) => view?.steps[n - 1]?.label ?? String(n);
  const className = (c: PlanCourse) => (c.course_id ? c.name || c.course_id : t("rsNoCourse"));

  return (
    <Modal title={t("spTitle")} subtitle={t("spLead")} size="xl" onClose={onClose}
           footer={<><span className="u-push" /><Button onClick={onClose}>{t("close")}</Button></>}>
      {failed && <Notice tone="warning" className="u-mb-12">{t("spLoadFailed")}</Notice>}
      {!view && !failed ? <Loading /> : view && (
        <div className="u-col u-gap-12">
          {/* Who the changes are for. */}
          <div className="u-row u-wrap u-gap-12">
            <span className="u-sm u-bold" id={whoId}>{t("spFor")}</span>
            <div className="vc-segmented" role="group" aria-labelledby={whoId}>
              {(["class", "one", "chosen"] as Who[]).map((w) => (
                <button key={w} type="button" aria-pressed={who === w} onClick={() => { setWho(w); setAction(null); }}>
                  {t(w === "class" ? "spClass" : w === "one" ? "spOne" : "spChosen")}
                </button>
              ))}
            </div>
            {view.courses.length > 1 && (
              <Select inline value={courseId ?? ""} aria-label={t("spClassPick")}
                      onChange={(e) => { setCourseId(e.target.value); setChosen(new Set()); setUserId(null); setAction(null); }}>
                {view.courses.map((c) => (
                  <option key={c.course_id} value={c.course_id}>{className(c)} · {c.students.length}</option>
                ))}
              </Select>
            )}
            {who === "one" && (
              <Select inline value={userId ?? ""} aria-label={t("spPickStudent")}
                      onChange={(e) => { setUserId(e.target.value ? Number(e.target.value) : null); setAction(null); }}>
                <option value="">{t("spPickStudent")}</option>
                {students.map((s) => <option key={s.user_id} value={s.user_id}>{s.username}</option>)}
              </Select>
            )}
          </div>
          {who === "chosen" && (
            <div className="u-row u-wrap u-gap-12">
              {students.map((s) => (
                <Check key={s.user_id} checked={chosen.has(s.user_id)} onChange={(on) => {
                  const next = new Set(chosen);
                  if (on) next.add(s.user_id); else next.delete(s.user_id);
                  setChosen(next);
                  setAction(null);
                }}><bdi>{s.username}</bdi></Check>
              ))}
              {chosen.size === 0 && <span className="u-muted u-sm">{t("spChooseSome")}</span>}
            </div>
          )}
          {grading && grading.total > 0 && (
            <p className="u-sm u-muted u-mb-0">
              {t("spGrading", { total: grading.total, possible: grading.possible, granted: grading.granted,
                                scale: grading.scale })}
            </p>
          )}

          <div className="vc-table-wrap">
            <table className="vc-table">
              <thead>
                <tr>
                  <th>{t("spColStep")}</th><th>{t("spColNeeds")}</th><th>{t("spColUsedBy")}</th>
                  <th>{t("spColIfOut")}</th><th>{t("spColPoints")}</th><th>{t("spColNow")}</th><th />
                </tr>
              </thead>
              <tbody>
                {view.steps.map((s) => {
                  const st = stateOf(s.n);
                  const out = st.mode !== null || !!st.some;
                  return (
                    <Fragment key={s.n}>
                      <tr>
                        <td><b dir="ltr">{s.label}</b> · {s.title}</td>
                        <td>{s.needs.map((x) => (
                          <span key={x.n} className="vc-badge" title={x.uses || undefined} dir="ltr">{x.label}</span>
                        ))}</td>
                        <td>{s.used_by.map((m) => <span key={m} className="vc-badge" dir="ltr">{label(m)}</span>)}</td>
                        <td><span className={`vc-badge ${IF_OUT[s.if_removed].tone}`}>{t(IF_OUT[s.if_removed].key)}</span></td>
                        <td className="u-nowrap">{s.points.output + s.points.questions || ""}</td>
                        <td>
                          {st.some ? <span className="vc-badge vc-badge--warning">
                            {t("spMixed", { n: st.some, k: chosen.size })}</span>
                            : st.mode === "removed" ? <span className="vc-badge vc-badge--danger">{t("spRemoved")}</span>
                            : st.mode === "skipped" ? <span className="vc-badge vc-badge--info">{t("spSkipped")}</span>
                            : <span className="u-muted u-sm">{t("spIn")}</span>}
                        </td>
                        <td className="u-nowrap">
                          {out ? (
                            <Button size="sm" icon={<RotateCcw />} disabled={!scope || busy} onClick={() => putBack(s.n)}>
                              {t("spRestore")}
                            </Button>
                          ) : (
                            <>
                              <Button size="sm" variant="quiet" icon={<Trash2 />} disabled={!scope || busy}
                                      onClick={() => begin(s.n, "removed")}>{t("spRemove")}</Button>
                              <Button size="sm" variant="quiet" icon={<SkipForward />} disabled={!scope || busy}
                                      onClick={() => begin(s.n, "skipped")}>{t("spSkip")}</Button>
                            </>
                          )}
                          <Button size="sm" variant="quiet" icon={<Pencil />} aria-label={t("spEdit")}
                                  onClick={() => setEditing(editing === s.n ? null : s.n)}>{t("spEdit")}</Button>
                        </td>
                      </tr>
                      {action?.n === s.n && (
                        <tr><td colSpan={7}>
                          <TakeOutPanel step={s} action={action} impact={impact} deps={deps} setDeps={setDeps}
                                        points={points} setPoints={setPoints} ready={ready} busy={busy}
                                        onApply={apply} onCancel={() => setAction(null)} />
                        </td></tr>
                      )}
                      {editing === s.n && (
                        <tr><td colSpan={7}>
                          <DepsEditor exerciseId={exerciseId} step={s} steps={view.steps}
                                      onSaved={async () => { setEditing(null); await load(); }}
                                      onCancel={() => setEditing(null)} />
                        </td></tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Modal>
  );
}

/** Taking one step out: what needs it, what to do with those, and how the points count. */
function TakeOutPanel({ step, action, impact, deps, setDeps, points, setPoints, ready, busy, onApply, onCancel }: {
  step: PlanStep;
  action: { n: number; mode: PlanMode };
  impact: PlanImpact | null;
  deps: DepsChoice | null;
  setDeps: (d: DepsChoice) => void;
  points: PointsMode | null;
  setPoints: (p: PointsMode) => void;
  ready: boolean;
  busy: boolean;
  onApply: () => void;
  onCancel: () => void;
}) {
  const { t } = useLang();
  if (!impact) return <Loading />;
  const core = impact.core.includes(step.n);
  const asking = action.mode === "removed" && impact.dependents.length > 0;
  return (
    <div className="u-col u-gap-12">
      <b>{t(action.mode === "removed" ? "spConfirmRemove" : "spConfirmSkip", { label: step.label })}</b>
      {impact.dependents.length === 0 ? <span className="u-sm u-muted">{t("spNoDependents")}</span> : (
        <div className="u-sm">
          {t("spDependents")}{" "}
          {impact.dependents.map((d) => (
            <span key={d.n} className="vc-badge" dir="ltr" title={d.needs.map((x) => x.uses).filter(Boolean).join(", ")}>
              {d.label}
            </span>
          ))}
        </div>
      )}
      {core && action.mode === "removed" && <Notice tone="warning">{t("spCore", { label: step.label })}</Notice>}
      {asking && (
        <fieldset className="u-col u-gap-6">
          <legend className="u-sm u-bold">{t("spDepsQuestion")}</legend>
          <Radio checked={deps === "also"} onChange={() => setDeps("also")}>{t("spDepsAlso")}</Radio>
          <Radio checked={deps === "skip"} onChange={() => setDeps("skip")}>{t("spDepsSkip", { label: step.label })}</Radio>
          {!core && <Radio checked={deps === "keep"} onChange={() => setDeps("keep")}>{t("spDepsKeep")}</Radio>}
        </fieldset>
      )}
      <fieldset className="u-col u-gap-6">
        <legend className="u-sm u-bold">{t("spPoints")}</legend>
        {POINTS.map((p) => (
          <Radio key={p.mode} checked={points === p.mode} onChange={() => setPoints(p.mode)}>{t(p.key)}</Radio>
        ))}
      </fieldset>
      <div className="u-row u-gap-12">
        <Button variant="primary" disabled={!ready} busy={busy} onClick={onApply}>{t("spApply")}</Button>
        <Button onClick={onCancel}>{t("spBack")}</Button>
      </div>
    </div>
  );
}

function Radio({ checked, onChange, children }: { checked: boolean; onChange: () => void; children: ReactNode }) {
  return (
    <label className="vc-check">
      <input type="radio" checked={checked} onChange={onChange} />
      <span>{children}</span>
    </label>
  );
}

/** A step's dependencies, saved into the exercise's package. */
function DepsEditor({ exerciseId, step, steps, onSaved, onCancel }: {
  exerciseId: string;
  step: PlanStep;
  steps: PlanStep[];
  onSaved: () => void;
  onCancel: () => void;
}) {
  const { t } = useLang();
  const toast = useToast();
  const [needs, setNeeds] = useState<Record<number, string>>(
    Object.fromEntries(step.needs.map((x) => [x.n, x.uses])));
  const [ifOut, setIfOut] = useState<IfRemoved>(step.if_removed);
  const [pOut, setPOut] = useState(step.points.output);
  const [pQ, setPQ] = useState(step.points.questions);
  const [saving, setSaving] = useState(false);
  const earlier = steps.filter((s) => s.n < step.n);

  const save = async () => {
    setSaving(true);
    try {
      await api.setStepDeps(exerciseId, step.n, {
        needs: Object.entries(needs).map(([n, uses]) => ({ step: steps[Number(n) - 1].label, uses })),
        if_removed: ifOut,
        points: { output: pOut, questions: pQ },
      });
      toast.success(t("spSaved"));
      onSaved();
    } catch (e) {
      toast.error(t("spFailed"), e);
      setSaving(false);
    }
  };

  return (
    <div className="u-col u-gap-12">
      <div>
        <div className="u-sm u-bold u-mb-4">{t("spEditNeeds")}</div>
        <div className="u-col u-gap-6">
          {earlier.map((s) => (
            <div key={s.n} className="u-row u-gap-12">
              <Check checked={s.n in needs} onChange={(on) => {
                const next = { ...needs };
                if (on) next[s.n] = next[s.n] ?? ""; else delete next[s.n];
                setNeeds(next);
              }}><bdi>{s.label}</bdi> · {s.title}</Check>
              {s.n in needs && (
                <Input small value={needs[s.n]} aria-label={t("spEditUses", { label: s.label })}
                       placeholder={t("spEditUses", { label: s.label })}
                       onChange={(e) => setNeeds({ ...needs, [s.n]: e.target.value })} />
              )}
            </div>
          ))}
        </div>
      </div>
      <div className="u-row u-wrap u-gap-12">
        <FormField label={t("spEditIfOut")} className="u-mb-0">
          <Select value={ifOut} onChange={(e) => setIfOut(e.target.value as IfRemoved)}>
            {(Object.keys(IF_OUT) as IfRemoved[]).map((k) => <option key={k} value={k}>{t(IF_OUT[k].key)}</option>)}
          </Select>
        </FormField>
        <FormField label={t("spEditPointsOut")} className="u-mb-0">
          <Input type="number" min={0} value={pOut} onChange={(e) => setPOut(Math.max(0, Number(e.target.value) || 0))} />
        </FormField>
        <FormField label={t("spEditPointsQ")} className="u-mb-0">
          <Input type="number" min={0} value={pQ} onChange={(e) => setPQ(Math.max(0, Number(e.target.value) || 0))} />
        </FormField>
      </div>
      <div className="u-row u-gap-12">
        <Button variant="primary" busy={saving} onClick={save}>{t("spSave")}</Button>
        <Button onClick={onCancel}>{t("spBack")}</Button>
      </div>
    </div>
  );
}
