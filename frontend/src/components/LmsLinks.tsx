import { useCallback, useEffect, useState } from "react";
import { lmsApi, type LmsLink } from "../api";
import { QueueLine } from "./JobStatus";

const STATUS: Record<string, string> = {
  removed: "datoteke kojih više nema u sustavu za učenje uklonjene su iz asistenta",
  new_version: "pronađene su nove ili promijenjene datoteke: nova verzija čeka vaš pregled",
  unchanged: "nema novih ni promijenjenih datoteka",
  busy: "prethodna verzija se još obrađuje; provjera se ponavlja sljedeći put",
  not_configured: "sinkronizacija za ovu platformu nije postavljena",
  failed: "provjera nije uspjela",
};

/** The LMS courses linked to this CMP course and their material sync. Off until the teacher
 * turns it on; found changes always become a draft to review (never live by themselves). */
export function LmsLinks({ kbId, onSynced }: { kbId: string; onSynced: () => void }) {
  const [links, setLinks] = useState<LmsLink[]>([]);
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState<string | null>(null);

  const load = useCallback(() => {
    lmsApi
      .links(kbId)
      .then(setLinks)
      .catch((e: Error) => setError(e.message));
  }, [kbId]);
  useEffect(load, [load]);

  // While a sync waits or runs (also one started earlier or by the 20-minute poll), refresh
  // until it is done; then the versions list gets the new draft.
  const queued = links.some((l) => l.queue);
  useEffect(() => {
    if (!waiting && !queued) return;
    const before = links.find((l) => l.id === waiting)?.last_sync_at;
    const t = setInterval(async () => {
      try {
        const fresh = await lmsApi.links(kbId);
        setLinks(fresh);
        const done = waiting
          ? fresh.find((l) => l.id === waiting)?.last_sync_at !== before ||
            !fresh.find((l) => l.id === waiting)?.queue
          : !fresh.some((l) => l.queue);
        if (done) {
          setWaiting(null);
          onSynced();
        }
      } catch {
        // try again at the next tick
      }
    }, 3000);
    return () => clearInterval(t);
  }, [waiting, queued, kbId, onSynced]);

  if (links.length === 0) return null;

  async function toggle(link: LmsLink) {
    try {
      await lmsApi.settings(kbId, link.id, !link.sync_enabled);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function setSections(link: LmsLink, section: string) {
    const chosen = link.auto_add_sections.includes(section)
      ? link.auto_add_sections.filter((x) => x !== section)
      : [...link.auto_add_sections, section];
    try {
      await lmsApi.settings(kbId, link.id, link.sync_enabled, chosen);
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function syncNow(link: LmsLink) {
    setError("");
    try {
      await lmsApi.syncNow(kbId, link.id);
      setWaiting(link.id);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section className="card">
      <h2>Sustav za učenje</h2>
      {links.map((l) => (
        <div key={l.id} className="lms-link">
          <p>
            <strong>{l.context_title ?? "Kolegij"}</strong> <span className="muted small">({l.platform})</span>
          </p>
          {l.sync_available ? (
            <>
              {(l.kind === "teams" || l.kind === "classroom") && (
                <SyncCourseId kbId={kbId} link={l} onSaved={load} onError={setError} />
              )}
              <label className="inline">
                <input type="checkbox" checked={l.sync_enabled} onChange={() => toggle(l)} />
                Svakih 20 minuta provjeri ima li novih ili promijenjenih datoteka (nova verzija uvijek
                čeka vaš pregled)
              </label>
              {l.sync_enabled && l.sections.length > 0 && (
                <fieldset className="sections">
                  <legend className="small">
                    Nove datoteke iz ovih cjelina objavi odmah, bez pregleda (ostale čekaju vaš pregled):
                  </legend>
                  {l.sections.map((sec) => (
                    <label key={sec} className="inline small">
                      <input
                        type="checkbox"
                        checked={l.auto_add_sections.includes(sec)}
                        onChange={() => setSections(l, sec)}
                      />
                      {sec}
                    </label>
                  ))}
                </fieldset>
              )}
              <div className="row actions">
                <button
                  type="button"
                  className="secondary"
                  disabled={waiting === l.id || !!l.queue}
                  onClick={() => syncNow(l)}
                >
                  {waiting === l.id || l.queue ? "Provjeravam…" : "Provjeri sada"}
                </button>
                {l.last_sync_at && (
                  <span className="small muted">
                    Zadnja provjera {new Date(l.last_sync_at).toLocaleString("hr-HR")}:{" "}
                    {STATUS[l.last_sync_status ?? ""] ?? l.last_sync_status}
                  </span>
                )}
              </div>
              {l.queue && <QueueLine queue={l.queue} what="Provjera sustava za učenje" />}
              {l.last_sync_report?.removed_files && l.last_sync_report.removed_files.length > 0 && (
                <p className="small muted">Uklonjeno: {l.last_sync_report.removed_files.join(", ")}</p>
              )}
              {l.last_sync_report?.removal_skipped && (
                <p className="small error">
                  Sustav za učenje nije vratio nijednu datoteku, pa ništa nije uklonjeno (provjerite pristup).
                </p>
              )}
            </>
          ) : (
            <p className="small muted">Automatsko preuzimanje materijala za ovu platformu nije postavljeno.</p>
          )}
        </div>
      ))}
      {error && <p className="error">{error}</p>}
    </section>
  );
}

const ID_LABEL = {
  teams: "ID tima (grupe) u Microsoft Teamsu",
  classroom: "ID kolegija u Google Classroomu",
};

/** Teams/Classroom: the id material sync uses, if the platform's course id is not it. */
function SyncCourseId({
  kbId,
  link,
  onSaved,
  onError,
}: {
  kbId: string;
  link: LmsLink;
  onSaved: () => void;
  onError: (message: string) => void;
}) {
  const [value, setValue] = useState(link.sync_course_id ?? "");
  const label = ID_LABEL[link.kind as "teams" | "classroom"];
  return (
    <form
      className="row small"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          await lmsApi.settings(kbId, link.id, link.sync_enabled, undefined, value.trim());
          onSaved();
        } catch (err) {
          onError((err as Error).message);
        }
      }}
    >
      <label className="grow">
        {label} (prazno: {link.context_id || "isti kao u sustavu"})
        <input value={value} onChange={(e) => setValue(e.target.value)} maxLength={300} />
      </label>
      <button type="submit" className="secondary">
        Spremi
      </button>
    </form>
  );
}
