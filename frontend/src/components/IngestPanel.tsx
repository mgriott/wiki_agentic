import { useCallback, useEffect, useRef, useState } from "react";
import { listJobs, uploadDocument, type Job } from "../api";
import { JobCard } from "./JobCard";
import type { ViewerTarget } from "./SourceViewer";

const ACCEPT = ".pdf,.docx,.xlsx,.pptx,.html,.htm,.md,.csv,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp";

export function IngestPanel({ onOpen }: { onOpen: (t: ViewerTarget) => void }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [dragging, setDragging] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => {
    listJobs().then(setJobs).catch((e) => setErrors((x) => [...x, String(e)]));
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 4000);
    return () => clearInterval(timer);
  }, [refresh]);

  async function upload(files: FileList | File[]) {
    setErrors([]);
    for (const file of Array.from(files)) {
      try {
        await uploadDocument(file);
      } catch (e) {
        setErrors((x) => [...x, `${file.name}: ${e instanceof Error ? e.message : e}`]);
      }
      refresh();
    }
  }

  return (
    <section>
      <div
        className={`dropzone ${dragging ? "dragging" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); upload(e.dataTransfer.files); }}
        onClick={() => input.current?.click()}
        role="button"
        tabIndex={0}
      >
        <p><strong>Arrastra documentos aquí</strong> o haz clic para elegir</p>
        <p className="muted">PDF, Word, Excel, PowerPoint, HTML, Markdown, CSV e imágenes · se procesan uno a uno</p>
        <input
          ref={input}
          type="file"
          multiple
          accept={ACCEPT}
          hidden
          onChange={(e) => e.target.files && upload(e.target.files)}
        />
      </div>
      {errors.map((e) => <p key={e} className="error">{e}</p>)}
      <div className="jobs">
        {jobs.length === 0 && <p className="muted">Aún no hay documentos.</p>}
        {jobs.map((job) => <JobCard key={job.job_id} job={job} onChange={refresh} onOpen={onOpen} />)}
      </div>
    </section>
  );
}
