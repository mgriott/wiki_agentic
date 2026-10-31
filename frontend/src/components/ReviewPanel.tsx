import { useEffect, useState } from "react";
import { reviewJob, type Job, type ValidationReport } from "../api";

/** Revisión humana: informe + Markdown a la izquierda + original a la derecha (§20). */
export function ReviewPanel({ job, report, onDone }: {
  job: Job; report: ValidationReport; onDone: () => void;
}) {
  const [markdown, setMarkdown] = useState("Cargando…");
  const [reviewer, setReviewer] = useState(() => localStorage.getItem("reviewer") ?? "");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const units = report.fidelity.low_coverage_units;
  const firstPage = units.find((u) => /^p\d+$/.test(u))?.slice(1);
  const source = `/api/v1/jobs/${job.job_id}/source${firstPage ? `#page=${firstPage}` : ""}`;

  useEffect(() => {
    fetch(`/api/v1/jobs/${job.job_id}/markdown`).then((r) => r.text()).then(setMarkdown);
  }, [job.job_id]);

  async function decide(decision: "approve" | "reject") {
    if (!reviewer.trim()) { setError("Indica quién revisa."); return; }
    setBusy(true);
    try {
      localStorage.setItem("reviewer", reviewer);
      await reviewJob(job.job_id, decision, reviewer, notes);
      onDone();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="review">
      <div className="review-report">
        <h3>Motivos</h3>
        <ul>{report.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        {units.length > 0 && <p><strong>Dónde mirar:</strong> {units.join(", ")}</p>}
        {report.fidelity.missing_numbers_sample.length > 0 && (
          <p><strong>Cifras ausentes:</strong> {report.fidelity.missing_numbers_sample.join(", ")}</p>
        )}
        {report.fidelity.missing_terms_sample.length > 0 && (
          <p><strong>Términos ausentes:</strong> {report.fidelity.missing_terms_sample.slice(0, 12).join(", ")}</p>
        )}
      </div>
      <div className="review-sides">
        <pre className="markdown" aria-label="Markdown canónico">{markdown}</pre>
        <iframe title="Original" src={source} className="viewer-frame" />
      </div>
      <div className="review-form">
        <input placeholder="Revisor" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
        <input placeholder="Notas (opcional)" value={notes} onChange={(e) => setNotes(e.target.value)} />
        <button className="primary" disabled={busy} onClick={() => decide("approve")}>Aprobar</button>
        <button className="danger" disabled={busy} onClick={() => decide("reject")}>Rechazar</button>
      </div>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
