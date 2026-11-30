import { useId, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { request, upload } from '../../apiClient';
import CustomerNav from '../../components/CustomerNav';
import Modal from '../../components/Modal';
import { Link } from '../../router';
import type { CustomerTopic, Ticket, Topic } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';
import { mailEnabled } from '../../publicConfig';

const MAX_IMAGES = 3;
const MAX_BYTES = 5 * 1024 * 1024;
type Errors = Partial<Record<'topic' | 'subject' | 'description' | 'images', string>>;
type FieldProps = { id: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string };

export default function SubmitTicket() {
  usePageTitle('Contact support');
  const [topic, setTopic] = useState<Topic | ''>('');
  // Categories come from the backend (admins edit them), grouped like Payment and billing, Technical issue...
  const topics = useApi(() => request<CustomerTopic[]>('customer', 'GET', '/customer/topics'), []);
  // The backend returns categories available to the customer's plan.
  const allowedTopics = topics.data ?? [];
  const groups: [string, CustomerTopic[]][] = [];
  for (const t of allowedTopics) {
    const g = groups.find(([name]) => name === t.group);
    if (g) g[1].push(t);
    else groups.push([t.group, [t]]);
  }
  const chosen = allowedTopics.find((t) => t.value === topic);
  const [subject, setSubject] = useState('');
  const [description, setDescription] = useState('');
  const [images, setImages] = useState<File[]>([]);
  const [errors, setErrors] = useState<Errors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [created, setCreated] = useState<string | null>(null);
  const [emailed, setEmailed] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Errors = {};
    if (!topic) errs.topic = 'Choose a topic.';
    if (subject.trim().length < 3) errs.subject = 'Add a short subject.';
    if (description.trim().length < 10) errs.description = 'Tell us a bit more (at least 10 characters).';
    if (images.length > MAX_IMAGES) errs.images = `Attach at most ${MAX_IMAGES} images.`;
    else if (images.some((f) => f.size > MAX_BYTES)) errs.images = 'Each image must be 5 MB or smaller.';
    setErrors(errs);
    if (Object.keys(errs).length) return;
    const form = new FormData();
    form.set('topic', topic);
    form.set('subject', subject.trim());
    form.set('description', description.trim());
    images.forEach((f) => form.append('images', f));
    setSubmitting(true);
    setSubmitError(null);
    try {
      const t = await upload<Ticket & { emailed?: boolean }>('customer', '/customer/tickets', form);
      setTopic('');
      setSubject('');
      setDescription('');
      setImages([]);
      setErrors({});
      if (fileRef.current) fileRef.current.value = '';
      setEmailed(t.emailed ?? mailEnabled());
      setCreated(t.reference);
    } catch (err) {
      setSubmitError(errText(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <CustomerNav />
      <main className="form-page">
        <h1 className="page-title">Contact support</h1>
        <form className="card form-card" onSubmit={submit} noValidate>
          <Field label="1. Topic" error={errors.topic}>
            {(a) => (
              <>
                <select {...a} value={topic} disabled={!topics.data} onChange={(e) => setTopic(e.target.value)}>
                  <option value="">{topics.data ? 'Select a topic' : 'Loading topics...'}</option>
                  {groups.map(([group, items]) => (
                    <optgroup key={group} label={group}>
                      {items.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                    </optgroup>
                  ))}
                </select>
                {chosen?.description && <span className="muted small">{chosen.description}</span>}
                {topics.error && <span className="error" role="alert">{topics.error}</span>}
              </>
            )}
          </Field>
          <Field label="2. Subject" error={errors.subject}>
            {(a) => <input {...a} type="text" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="e.g. Someone posted an abusive voush on my profile" />}
          </Field>
          <Field label="3. Description" error={errors.description}>
            {(a) => <textarea {...a} rows={6} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What happened, what you expected, and anything you've already tried." />}
          </Field>
          <Field label={<>4. Screenshots <span className="muted">(optional, up to 3 images)</span></>} error={errors.images}>
            {(a) => (
              <>
                <input {...a} ref={fileRef} type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple onChange={(e) => setImages(Array.from(e.target.files ?? []))} />
                {images.length > 0 && <span className="muted small">{images.map((f) => f.name).join(', ')}</span>}
              </>
            )}
          </Field>
          {submitError && <p className="error" role="alert">{submitError}</p>}
          <div className="form-footer">
            <p className="routing-note">We reply here and by email. Keep the reference in the subject if you answer by email.</p>
            <button className="btn btn-primary" type="submit" disabled={submitting} ref={button}>
              {submitting ? 'Submitting...' : 'Submit request'}
            </button>
          </div>
        </form>
      </main>
      {created && (
        <Modal labelledBy="submitted-title" onClose={() => setCreated(null)} returnFocus={button}>
          <div className="check" aria-hidden="true">✓</div>
          <h2 id="submitted-title">Request submitted</h2>
          <p>Your ticket number is <strong>{created}</strong>. {emailed ? 'We emailed you a copy.' : 'Email is not turned on, so we did not send a copy.'}</p>
          <div className="modal-actions">
            <Link className="btn btn-secondary" to="/support/tickets">View all tickets</Link>
            <Link className="btn btn-primary" to={`/support/tickets/${created}`}>View ticket</Link>
          </div>
        </Modal>
      )}
    </>
  );
}

function Field({ label, error, children }: { label: ReactNode; error?: string; children: (a: FieldProps) => ReactNode }) {
  const id = useId();
  const errId = `${id}-err`;
  return (
    <div className={`field${error ? ' field--error' : ''}`}>
      <label className="field-label" htmlFor={id}>{label}</label>
      {children({ id, 'aria-invalid': error ? true : undefined, 'aria-describedby': error ? errId : undefined })}
      {error && <span className="error" id={errId} role="alert">{error}</span>}
    </div>
  );
}
