export function DiagramPane({ svg, note }: { svg: string; note?: string }) {
  if (!svg) return null;
  return (
    <div className="models-cdl">
      <div className="models-diagram" dangerouslySetInnerHTML={{ __html: svg }} aria-label="Block diagram" />
      {note && <p className="note">{note}</p>}
    </div>
  );
}