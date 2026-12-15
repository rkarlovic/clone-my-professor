import type { JobProgress, QueuePlace } from "../api";

/** "45 s", "3 min", "1 h 5 min" (rounded: these are estimates). */
export function duration(seconds: number): string {
  if (seconds < 60) return `${Math.max(Math.round(seconds), 1)} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** Croatian plural of "posao" (job). */
export function jobs(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} posao`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${n} posla`;
  return `${n} poslova`;
}

const STAGE: Record<string, string> = {
  prepare: "pripremam obradu",
  copy: "prenosim nepromijenjene datoteke iz prethodne verzije",
  parse: "čitam datoteku",
  context: "pišem kratke opise odlomaka",
  embed: "pripremam odlomke za pretraživanje",
  store: "spremam",
  write: "pišem provjerna pitanja",
  search: "provjeravam pronalazi li asistent prave slajdove",
};

/** A waiting job: how many jobs run before it (other courses' too: there is one worker). */
export function QueueLine({ queue, what }: { queue: QueuePlace; what: string }) {
  if (queue.running) return <p className="small muted">{what}: počinje…</p>;
  return (
    <p className="small muted">
      {what} čeka u redu
      {queue.ahead === 0
        ? " i počinje za koji trenutak."
        : `: ispred je ${jobs(queue.ahead)} (poslovi se obavljaju jedan po jedan, i za druge kolegije). Počinje sam od sebe.`}
    </p>
  );
}

/** A running job: file, step, counts, time so far and the estimate of the time left. */
export function ProgressLine({ progress: p }: { progress: JobProgress }) {
  const parts: string[] = [];
  if (p.file && p.files && p.files > 1) parts.push(`Datoteka ${p.file_no} od ${p.files}: ${p.file}`);
  else if (p.file) parts.push(p.file);
  if (parts.length && p.pages) parts[0] += ` (${p.pages} str.)`;
  let step = STAGE[p.stage ?? ""] ?? "radim";
  if (p.total) step += ` ${p.done ?? 0}/${p.total}`;
  parts.push(step);
  const left = p.seconds_left;
  const elapsed = p.elapsed ?? 0;
  const timing =
    left == null
      ? `Traje ${duration(elapsed)}.`
      : left < 15
        ? `Traje ${duration(elapsed)}, uskoro gotovo.`
        : `Traje ${duration(elapsed)}, još otprilike ${duration(left)}.`;
  return (
    <div className="small muted job-progress">
      <p>
        {parts.join(" · ")}. {timing}
      </p>
      {left != null && elapsed + left > 0 && (
        <progress max={1} value={Math.min(elapsed / (elapsed + left), 1)} aria-label="Napredak" />
      )}
    </div>
  );
}
