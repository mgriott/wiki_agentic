# Proyectos, hilos, notas y políticas

Pestañas **Proyectos** y **Políticas** de la interfaz (ADR-038/039/040).

## Uso
1. **Proyectos → Nuevo proyecto:** nombre, tema, contexto y los documentos publicados que podrá consultar (al menos uno).
   El tema y el contexto orientan al asistente; **no son fuente ni se citan**.
2. Dentro del proyecto: **Nuevo hilo** para conversar; los hilos quedan guardados (se reabren con sus citas), se
   renombran y se eliminan. Cada pregunta busca solo en los documentos del proyecto.
3. **Notas del proyecto:** memoria que tú controlas. «Guardar como nota» en una respuesta propone el texto (sin las
   citas) para que lo edites y apruebes.
4. **Políticas:** instrucciones de estilo o enfoque. Las globales valen en todos los proyectos; cada proyecto suma las
   suyas. Van después de las **reglas fijas** y no pueden anularlas.
5. **Bloquear respuestas sin citas válidas** (Políticas): encendido por defecto.

## Datos
- `data/db/projects.sqlite` (respaldar junto con las demás bases). `wiki reindex` no lo toca.
- Los hilos de proyectos no se podan por retención; los del chat suelto, sí (30 días).
- Eliminar un proyecto borra sus hilos, notas y políticas.

## Dónde mirar si algo falla
- Telemetría: `wiki trace <thread>`; eventos `guardrail.block` (respuesta bloqueada) y `project.record_failed`.
- Un documento retirado de la wiki deja de verse en los proyectos que lo tenían, sin error.
