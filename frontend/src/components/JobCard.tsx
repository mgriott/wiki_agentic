import { useEffect, useState } from "react";
import {
  getJob, PIPELINE, retryJob, subscribeJob, TERMINAL,
  type Job, type JobDetail, type JobEvent, type JobState,
} from "../api";
import { ReviewPanel } from "./ReviewPanel";
import type { ViewerTarget } from "./SourceViewer";

const LABEL: Record<JobState, string> = {
  RECEIVED: "Recibido", EXTRACTED: "Convertido", NORMALIZED: "Normalizado",
  VALIDATED: "Validado", NEEDS_REVIEW: "En revisión", CHUNKED: "Segmentado",
  INDEXED: "Indexado", PUBLISHED: "Publicado", DUPLICATE: "Duplicado", REJECTED: "Rechazado",
  FAILED: "Fallido", QUARANTINED: "Cuarentena",
};

export const stateLabel = (s: JobState) => LABEL[s] ?? s;

function reached(events: JobEvent[], state: JobState): JobState[] {
  const seen = new Set(events.map((e) => e.state));
  seen.add(state);
  return PIPELINE.filter((s) => seen.has(s));
}

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)} %`);

export function JobCard({ job, onChange, onOpen }: {
  job: Job; onChange: () => void; onOpen: (t: ViewerTarget) => void;
}) {
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [live, setLive] = useState<JobEvent[]>([]);
  const [reviewing, setReviewing] = useState(false);
  const active = !TERMINAL.includes(job.state) && job.state !== "NEEDS_REVIEW";

  useEffect(() => {
    getJob(job.job_id).then(setDetail).catch(() => undefined);
    if (!active) return;
    setLive([]);
    return subscribeJob(
      job.job_id,
      (e) => setLive((prev) => [...prev, e]),
      () => { getJob(job.job_id).then(setDetail); onChange(); },
    );
  }, [job.job_id, job.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const events = detail?.events ?? [];
  const merged = [...events, ...live.filter((l) => !events.some((e) => e.ts === l.ts && e.message === l.message))];
  const state = (merged.at(-1)?.state as JobState | undefined) ?? job.state;
  const done = reached(merged, state);
  const report = detail?.validation_report;
  const chunks = merged.find((e) => e.state === "CHUNKED")?.data?.chunks as number | undefined;

  return (
    <article className={`job job-${state.toLowerCase()}`}>
      <header className="job-head">
        <div>
          <strong>{job.original_name}</strong>
          {job.doc_id && <span className="muted"> · {job.doc_id}</span>}
        </div>
        <span className={`badge badge-${state.toLowerCase()}`}>{stateLabel(state)}</span>
      </header>

      <ol className="timeline" aria-label="Progreso">
        {PIPELINE.map((s) => (
          <li key={s} className={done.includes(s) ? "done" : ""}>{stateLabel(s)}</li>
        ))}
      </ol>
      {active && merged.length > 0 && <p className="muted live">{merged.at(-1)!.message}</p>}
      {(detail?.error ?? job.error) && state !== "PUBLISHED" && (
        <p className="error">{detail?.error ?? job.error}</p>
      )}

      {report && (state === "PUBLISHED" || state === "NEEDS_REVIEW") && (
        <dl className="result">
          <div><dt>Términos</dt><dd>{pct(report.fidelity.token_coverage)}</dd></div>
          <div><dt>Cifras</dt><dd>{pct(report.fidelity.numeric_coverage)}</dd></div>
          <div><dt>Verificación</dt><dd>{report.verification === "verified" ? "✅ verificada" : "⚠️ sin verificar"}</dd></div>
          {chunks != null && <div><dt>Fragmentos</dt><dd>{chunks}</dd></div>}
          {report.structural?.stats?.headings != null && (
            <div><dt>Encabezados</dt><dd>{report.structural.stats.headings}</dd></div>
          )}
        </dl>
      )}

      <div className="job-actions">
        {state === "PUBLISHED" && job.doc_id && (
          <button onClick={() => onOpen({ docId: job.doc_id!, title: job.original_name })}>Ver original</button>
        )}
        {state === "NEEDS_REVIEW" && (
          <button className="primary" onClick={() => setReviewing(!reviewing)}>
            {reviewing ? "Cerrar revisión" : "Revisar"}
          </button>
        )}
        {state === "FAILED" && (
          <button onClick={() => retryJob(job.job_id).then(onChange)}>Reintentar</button>
        )}
      </div>
      {reviewing && report && (
        <ReviewPanel job={job} report={report} onDone={() => { setReviewing(false); onChange(); }} />
      )}
    </article>
  );
}
