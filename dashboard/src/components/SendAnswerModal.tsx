import { useEffect, useId, useMemo, useState } from "react";
import { Send } from "lucide-react";
import { api } from "../api";
import type { AnswerKind, AnswerStep, ResetOverview, SendAnswerBody } from "../types";
import { useLang, type StringKey } from "../i18n";
import { Button, Check, FormField, Loading, Modal, Notice, Select, Textarea, useToast } from "./ui";

/** Who the dialog opens on: a student (a card, a question in the review queue),
 *  or a class (the pacing panel), and the step to start on. */
export interface AnswerTarget {
  student?: { session_id: string; username: string };
  /** The class: a course, "" = the students outside every course. */
  courseId?: string;
  step?: number | null;
}

const KINDS: { kind: AnswerKind; label: StringKey }[] = [
  { kind: "question", label: "saKindQuestion" },
  { kind: "result", label: "saKindResult" },
  { kind: "solution", label: "saKindSolution" },
  { kind: "text", label: "saKindText" },
];

type Who = "student" | "chosen" | "class";

/** The lecturer sends the exact answer (backend/sent_answers.py): a question's
 *  model answer, the step's correct result, its solution, or their own text,
 *  to one student, chosen students, or the whole class. The text is composed
 *  from the exercise's package and can be edited before it is sent. */
export function SendAnswerModal({ exerciseId, target, onClose, onSent }: {
  exerciseId: string;
  target: AnswerTarget;
  onClose: () => void;
  onSent?: () => void;
}) {
  const { t } = useLang();
  const toast = useToast();
  const whatId = useId();
  const whoId = useId();
  const [steps, setSteps] = useState<AnswerStep[] | null>(null);
  const [overview, setOverview] = useState<ResetOverview | null>(null);
  const [failed, setFailed] = useState(false);
  const [n, setN] = useState<number>(target.step && target.step > 0 ? target.step : 1);
  const [kind, setKind] = useState<AnswerKind>("solution");
  const [qi, setQi] = useState(0);
  const [text, setText] = useState("");
  const [edited, setEdited] = useState(false);
  const [who, setWho] = useState<Who>(target.student ? "student" : "class");
  const [courseId, setCourseId] = useState<string | null>(target.courseId ?? null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [sending, setSending] = useState(false);

  useEffect(() => {
    let live = true;
    Promise.all([api.answerOptions(exerciseId), api.resetOverview(exerciseId)])
      .then(([o, v]) => {
        if (!live) return;
        setSteps(o.steps);
        setOverview(v);
        // A student without a given step: the step they are on (past the last one: the last).
        const mine = target.student
          ? v.courses.flatMap((c) => c.students.map((s) => ({ c, s }))).find(({ s }) => s.session_id === target.student?.session_id)
          : undefined;
        if (!target.step && mine?.s.step) setN(Math.min(mine.s.step, o.steps.length));
        if (courseId === null) setCourseId(mine?.c.course_id ?? v.courses[0]?.course_id ?? "");
      })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exerciseId]);

  const step = steps?.find((s) => s.n === n) ?? steps?.[0] ?? null;
  const has = (k: AnswerKind) =>
    k === "text" || (!!step && (k === "question" ? step.questions.length > 0 : !!step[k].trim()));

  // A step without what was picked: the first kind it has.
  useEffect(() => {
    if (step && !has(kind)) setKind((["solution", "result", "question", "text"] as AnswerKind[]).find(has) ?? "text");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step?.n]);

  // The text follows the choice until the lecturer edits it.
  const composed = !step ? "" : kind === "question" ? step.questions[qi]?.answer ?? ""
    : kind === "text" ? "" : step[kind];
  useEffect(() => { if (!edited) setText(composed); }, [composed, edited]);

  const course = overview?.courses.find((c) => c.course_id === courseId) ?? null;
  const recipients = who === "student" ? (target.student ? 1 : 0)
    : who === "chosen" ? chosen.size : course?.students.length ?? 0;
  const ready = !!step && text.trim() !== "" && recipients > 0 && (kind !== "question" || !!step.questions[qi]);

  const body = useMemo<SendAnswerBody | null>(() => {
    if (!step) return null;
    const base: SendAnswerBody = {
      step: step.n, kind, text,
      ...(kind === "question" ? { question: step.questions[qi]?.q ?? "" } : {}),
    };
    if (who === "student" && target.student) return { ...base, session_ids: [target.student.session_id] };
    if (who === "chosen") return { ...base, user_ids: [...chosen] };
    return { ...base, whole_class: true, course_id: courseId ?? "" };
  }, [step, kind, text, qi, who, chosen, courseId, target.student]);

  const send = async () => {
    if (!ready || !body || sending) return;
    setSending(true);
    try {
      const r = await api.sendAnswer(exerciseId, body);
      toast.success(t("saSent", { n: r.sent + r.skipped }));
      onSent?.();
      onClose();
    } catch (e) {
      toast.error(t("saFailed"), e);
      setSending(false);
    }
  };

  const className = (id: string, name: string) => (id ? name || id : t("rsNoCourse"));

  return (
    <Modal
      title={t("saTitle")}
      subtitle={t("saLead")}
      size="lg"
      dirty={edited && !sending}
      onClose={onClose}
      footer={
        <>
          <span className="u-push" />
          <Button onClick={onClose}>{t("cancel")}</Button>
          <Button variant="primary" icon={<Send />} busy={sending} disabled={!ready} onClick={send}>
            {t("saSend")}
          </Button>
        </>
      }
    >
      {failed && <Notice tone="warning" className="u-mb-12">{t("saLoadFailed")}</Notice>}
      {!steps && !failed ? <Loading /> : steps && (
        <div className="u-col u-gap-12">
          <FormField label={t("saStep")} className="u-mb-0">
            <Select value={n} onChange={(e) => { setN(Number(e.target.value)); setQi(0); setEdited(false); }}>
              {steps.map((s) => <option key={s.n} value={s.n}>{s.label} · {s.title}</option>)}
            </Select>
          </FormField>

          <div>
            <div className="u-sm u-bold u-mb-4" id={whatId}>{t("saWhat")}</div>
            <div className="vc-segmented" role="group" aria-labelledby={whatId}>
              {KINDS.map(({ kind: k, label }) => (
                <button key={k} type="button" aria-pressed={kind === k} disabled={!has(k)}
                        title={has(k) ? undefined : t("saNotInPackage")}
                        onClick={() => { setKind(k); setEdited(false); }}>
                  {t(label)}
                </button>
              ))}
            </div>
          </div>

          {kind === "question" && step && step.questions.length > 0 && (
            <FormField label={t("saQuestion")} className="u-mb-0">
              <Select value={qi} onChange={(e) => { setQi(Number(e.target.value)); setEdited(false); }}>
                {step.questions.map((q) => <option key={q.i} value={q.i}>{q.q}</option>)}
              </Select>
            </FormField>
          )}

          <FormField label={t("saText")} hint={t("saTextHint")} className="u-mb-0">
            {/* Each line in its own direction: a Hebrew sentence right to left, a line of code left to right. */}
            <Textarea value={text} rows={12} dir="auto" style={{ unicodeBidi: "plaintext", textAlign: "start" }}
                      onChange={(e) => { setText(e.target.value); setEdited(true); }} />
          </FormField>

          <div>
            <div className="u-sm u-bold u-mb-4" id={whoId}>{t("saTo")}</div>
            <div className="vc-segmented" role="group" aria-labelledby={whoId}>
              {target.student && (
                <button type="button" aria-pressed={who === "student"} onClick={() => setWho("student")}>
                  <bdi>{target.student.username}</bdi>
                </button>
              )}
              <button type="button" aria-pressed={who === "chosen"} onClick={() => setWho("chosen")}>{t("saToChosen")}</button>
              <button type="button" aria-pressed={who === "class"} onClick={() => setWho("class")}>{t("saToClass")}</button>
            </div>
          </div>

          {who !== "student" && overview && (
            <>
              {overview.courses.length > 1 && (
                <FormField label={t("saClass")} className="u-mb-0">
                  <Select value={courseId ?? ""} onChange={(e) => { setCourseId(e.target.value); setChosen(new Set()); }}>
                    {overview.courses.map((c) => (
                      <option key={c.course_id} value={c.course_id}>
                        {className(c.course_id, c.name)} · {c.students.length}
                      </option>
                    ))}
                  </Select>
                </FormField>
              )}
              {!course || course.students.length === 0 ? (
                <p className="u-muted u-sm">{t("saNobody")}</p>
              ) : who === "chosen" ? (
                <div className="u-col u-gap-6">
                  {course.students.map((s) => (
                    <Check key={s.user_id} checked={chosen.has(s.user_id)} onChange={(on) => {
                      const next = new Set(chosen);
                      if (on) next.add(s.user_id); else next.delete(s.user_id);
                      setChosen(next);
                    }}>
                      <bdi>{s.username}</bdi>
                    </Check>
                  ))}
                  {chosen.size === 0 && <span className="u-muted u-sm">{t("saChooseSome")}</span>}
                </div>
              ) : null}
            </>
          )}
        </div>
      )}
    </Modal>
  );
}
