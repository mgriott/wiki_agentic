import { useEffect, useState } from "react";
import { getGuardrails, listFixedRules, setGuardrails, type FixedRule } from "../api";
import { PolicyList } from "./PolicyList";

/** Sección de políticas y guardarraíles (ADR-040). */
export function PoliciesPanel() {
  const [rules, setRules] = useState<FixedRule[]>([]);
  const [strict, setStrict] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listFixedRules().then(setRules).catch((e) => setError(String(e)));
    getGuardrails().then((g) => setStrict(g.strict_citations)).catch((e) => setError(String(e)));
  }, []);

  async function toggle(value: boolean) {
    setError(null);
    try {
      setStrict((await setGuardrails(value)).strict_citations);
    } catch (e) {
      setError(String(e));
    }
  }

  return (
    <section className="policies">
      <h2>Políticas y guardarraíles</h2>
      <p className="muted">
        Cómo funciona: el modelo ayuda a formular la búsqueda y a redactar; la <strong>evidencia sale
        solo de los documentos</strong> recuperados y cada afirmación se cita. Estas reglas protegen ese flujo.
      </p>

      <h3>Reglas fijas</h3>
      <ul className="rules">
        {rules.map((r) => (
          <li key={r.id}>
            <strong>{r.title}</strong> <span className="pill">{r.enforcement}</span>
            <p>{r.description}</p>
          </li>
        ))}
      </ul>

      <h3>Guardarraíl de citas</h3>
      <label className="switch">
        <input type="checkbox" checked={strict ?? true} disabled={strict === null}
               onChange={(e) => toggle(e.target.checked)} />
        Bloquear respuestas sin citas válidas
      </label>
      <p className="muted">
        Encendido: si tras un intento de corrección la respuesta cita algo no recuperado o no cita nada,
        se reemplaza por «evidencia insuficiente» y los fragmentos encontrados. Apagado: se entrega con un aviso.
      </p>

      <h3>Políticas globales</h3>
      <p className="muted">
        Valen en todos los proyectos y van después de las reglas fijas; no pueden anularlas. Cada proyecto
        puede sumar las suyas.
      </p>
      <PolicyList />
      {error && <p className="error">{error}</p>}
    </section>
  );
}
