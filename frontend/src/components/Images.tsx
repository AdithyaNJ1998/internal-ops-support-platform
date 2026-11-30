import { useEffect, useState } from 'react';
import { blobUrl } from '../apiClient';
import type { Who } from '../apiClient';
import type { Attachment } from '../types';

// Ticket images come from signed-in routes only, so they are loaded as blobs, never public URLs.
// The effect depends on attachment ids, not the array identity, so a parent re-render does not refetch.
export default function Images({ who, base, items }: { who: Who; base: string; items: Attachment[] }) {
  const [urls, setUrls] = useState<Record<number, string>>({});
  const [failed, setFailed] = useState<Record<number, string>>({});
  const itemKey = items.map((a) => a.id).join(',');
  useEffect(() => {
    let live = true;
    const made: string[] = [];
    setFailed({});
    items.forEach((a) => {
      blobUrl(who, `${base}/attachments/${a.id}`)
        .then((u) => {
          if (!live) {
            URL.revokeObjectURL(u);
            return;
          }
          made.push(u);
          setUrls((m) => ({ ...m, [a.id]: u }));
        })
        .catch(() => {
          if (live) setFailed((m) => ({ ...m, [a.id]: a.filename }));
        });
    });
    return () => {
      live = false;
      made.forEach((u) => URL.revokeObjectURL(u));
    };
    // itemKey captures the ids. `items` is read once per id set.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [who, base, itemKey]);
  if (items.length === 0) return null;
  return (
    <ul className="image-list">
      {items.map((a) => (
        <li key={a.id}>
          {urls[a.id] ? (
            <a href={urls[a.id]} target="_blank" rel="noreferrer" title={a.filename}>
              <img src={urls[a.id]} alt={a.filename} />
            </a>
          ) : failed[a.id] ? (
            <span className="error small">Could not load {a.filename}.</span>
          ) : (
            <span className="muted small">Loading {a.filename}...</span>
          )}
        </li>
      ))}
    </ul>
  );
}
