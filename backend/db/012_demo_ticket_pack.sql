-- Extra demo tickets so every screen and rule has something to show (Vishu, 3 Nov). Development only.
-- Covers: every status, every active category (plus one old inactive one), every staff member as owner,
-- customers on every plan (free, basic, pro, premium, suspended, duplicate account), public replies,
-- internal notes and email replies, ratings up/down/none, reopened once/twice/escalated, waiting on the
-- customer for more than 5 days (auto-resolve), plan upgrade requests, very long text, and resolved
-- tickets spread over the last 14 months for the Reports and Team performance date ranges.
-- Runs once: it does nothing if the pack is already there (or after "Reset demo data" it loads again).

CREATE OR REPLACE FUNCTION pg_temp.demo_staff(who text) RETURNS bigint LANGUAGE sql AS
$$ SELECT id FROM staff WHERE email = who || '@voushify.com' $$;

CREATE OR REPLACE FUNCTION pg_temp.demo_msg(t bigint, who text, body text, days_ago numeric,
                                            internal boolean DEFAULT false, by_email boolean DEFAULT false)
RETURNS void LANGUAGE sql AS $$
  INSERT INTO ticket_messages (ticket_id, author_type, staff_id, visibility, via, body, created_at)
  VALUES (t, CASE WHEN who IS NULL THEN 'user' ELSE 'ops' END, pg_temp.demo_staff(who),
          CASE WHEN internal THEN 'internal' ELSE 'public' END, CASE WHEN by_email THEN 'email' ELSE 'web' END,
          body, now() - make_interval(secs => days_ago * 86400));
$$;

-- One ticket: customer, category, subject, description, age in days, status, owner (email name or NULL),
-- days ago it was resolved (resolved only), rating (1, -1 or NULL), rating comment.
CREATE OR REPLACE FUNCTION pg_temp.demo_ticket(cust text, cat text, subj text, descr text, age numeric,
                                               st text DEFAULT 'open', own text DEFAULT NULL,
                                               resolved_ago numeric DEFAULT NULL, rate smallint DEFAULT NULL,
                                               rate_comment text DEFAULT NULL)
RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE
  t bigint; email text; name text;
  created timestamptz := now() - make_interval(secs => age * 86400);
  resolved timestamptz := CASE WHEN resolved_ago IS NULL THEN NULL ELSE now() - make_interval(secs => resolved_ago * 86400) END;
  owner_id bigint := pg_temp.demo_staff(own);
BEGIN
  SELECT c.e, c.n INTO email, name FROM (VALUES
    ('u_1001', 'maya.patel@example.com', 'Maya Patel'), ('u_1002', 'leo.martins@example.com', 'Leo Martins'),
    ('u_1003', 'sara.kim@example.com', 'Sara Kim'), ('u_1004', 'omar.haddad@example.com', 'Omar Haddad'),
    ('u_1005', 'priya.nair@example.com', 'Priya Nair'), ('u_1006', 'jonah.reed@example.com', 'Jonah Reed'),
    ('u_1007', 'elena.rossi@example.com', 'Elena Rossi'), ('u_1008', 'kofi.mensah@example.com', 'Kofi Mensah'),
    ('u_1009', 'maya.patel.old@example.com', 'Maya Patel (old account)')) AS c(id, e, n) WHERE c.id = cust;
  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, owner_id,
                       created_at, updated_at, resolved_at, rating, rating_comment, rated_at)
  VALUES (cust, email, name, cat, subj, descr, st, owner_id, created,
          COALESCE(resolved, created + make_interval(secs => LEAST(age, 1) * 43200)), resolved, rate, rate_comment,
          CASE WHEN rate IS NULL THEN NULL ELSE resolved + interval '2 hours' END)
  RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, kind, new_value, created_at) VALUES (t, 'created', 'open', created);
  INSERT INTO ticket_messages (ticket_id, author_type, body, created_at) VALUES (t, 'user', descr, created);
  IF owner_id IS NOT NULL THEN
    INSERT INTO ticket_events (ticket_id, kind, new_value, created_at)
    VALUES (t, 'owner_changed', (SELECT s.name FROM staff s WHERE s.id = owner_id), created + interval '1 minute');
  END IF;
  IF st IN ('in_progress', 'resolved') AND owner_id IS NOT NULL THEN
    INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value, created_at)
    VALUES (t, owner_id, 'status_changed', 'open', 'in_progress', created + interval '30 minutes');
  END IF;
  IF st = 'resolved' THEN
    INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value, created_at)
    VALUES (t, owner_id, 'status_changed', 'in_progress', 'resolved', resolved);
    IF rate IS NOT NULL THEN
      INSERT INTO ticket_events (ticket_id, kind, new_value, created_at)
      VALUES (t, 'rated', CASE WHEN rate = 1 THEN 'Thumbs up' ELSE 'Thumbs down' END
                          || COALESCE(': ' || rate_comment, ''), resolved + interval '2 hours');
    END IF;
  END IF;
  RETURN t;
END $$;

-- Waiting on the customer since a number of days (the auto-resolve clock starts here).
CREATE OR REPLACE FUNCTION pg_temp.demo_wait(t bigint, who text, question text, days_ago numeric) RETURNS void
LANGUAGE sql AS $$
  INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value, created_at)
  VALUES (t, pg_temp.demo_staff(who), 'status_changed', 'in_progress', 'waiting_on_user',
          now() - make_interval(secs => days_ago * 86400));
  SELECT pg_temp.demo_msg(t, who, question, days_ago);
  UPDATE tickets SET status = 'waiting_on_user', updated_at = now() - make_interval(secs => days_ago * 86400) WHERE id = t;
$$;

-- Reopened by the customer: past owners are kept so the ticket goes to someone new.
CREATE OR REPLACE FUNCTION pg_temp.demo_reopen(t bigint, times int, past text[], now_owner text, days_ago numeric)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE p text; i int;
BEGIN
  FOREACH p IN ARRAY past LOOP
    INSERT INTO ticket_past_owners (ticket_id, staff_id, released_at)
    VALUES (t, pg_temp.demo_staff(p), now() - make_interval(secs => days_ago * 86400)) ON CONFLICT DO NOTHING;
  END LOOP;
  FOR i IN 1..times LOOP
    INSERT INTO ticket_events (ticket_id, kind, old_value, new_value, created_at)
    VALUES (t, 'reopened', 'resolved', 'open', now() - make_interval(secs => (days_ago + times - i) * 86400));
  END LOOP;
  UPDATE tickets SET reopen_count = times, status = 'in_progress', resolved_at = NULL, owner_id = pg_temp.demo_staff(now_owner),
         escalated = times >= 3, escalated_at = CASE WHEN times >= 3 THEN now() - make_interval(secs => days_ago * 86400) END,
         updated_at = now() - make_interval(secs => days_ago * 86400)
   WHERE id = t;
  IF times >= 3 THEN
    INSERT INTO ticket_events (ticket_id, kind, new_value, created_at)
    VALUES (t, 'escalated', 'Reopened ' || times || ' times', now() - make_interval(secs => days_ago * 86400));
  END IF;
  INSERT INTO ticket_events (ticket_id, kind, new_value, created_at)
  VALUES (t, 'owner_changed', (SELECT name FROM staff WHERE id = pg_temp.demo_staff(now_owner)),
          now() - make_interval(secs => days_ago * 86400) + interval '1 minute');
END $$;

DO $$
DECLARE t bigint; r record;
BEGIN
  -- Already loaded? (u_1009's ticket can be merged away by a fix tool, so look for the upgrade request too.)
  IF EXISTS (SELECT 1 FROM tickets WHERE customer_user_id = 'u_1009')
     OR EXISTS (SELECT 1 FROM plan_change_requests WHERE customer_user_id = 'u_1005') THEN RETURN; END IF;
  IF pg_temp.demo_staff('ava.agent') IS NULL THEN RETURN; END IF;

  -- New today, not picked up yet (auto-assign gives them an owner when the API starts).
  PERFORM pg_temp.demo_ticket('u_1005', 'verification', 'Student ID rejected three times',
    'I uploaded my university card three times and it keeps saying the photo is unreadable. It is a clear photo.', 0.05);
  PERFORM pg_temp.demo_ticket('u_1006', 'tech_page_error', 'Profile page is blank on Safari',
    'When I open my profile on Safari 17 the page is completely white. Chrome works fine.', 0.2);
  PERFORM pg_temp.demo_ticket('u_1007', 'feedback_suggestion', 'Let me download my voushes as a PDF',
    'It would be great to download all my public voushes as one PDF to attach to job applications.', 0.5);
  PERFORM pg_temp.demo_ticket('u_1004', 'other', 'Why was my account suspended?',
    'I can''t log in and it says my account is suspended. Nobody told me why.', 0.8);
  PERFORM pg_temp.demo_ticket('u_1004', 'uncategorized', 'General support request',
    'I need assistance with a request that does not fit any of the available support categories.', 0.1);
  -- In progress, with replies, internal notes and an email reply from the customer.
  t := pg_temp.demo_ticket('u_1008', 'tech_notifications', 'Not getting any emails from Voushify',
    'I stopped receiving voush request emails about a week ago. Spam folder is empty too.', 1, 'in_progress', 'ben.agent');
  PERFORM pg_temp.demo_msg(t, 'ben.agent', 'Thanks Kofi. I''ve checked and your email was on our bounce list. I removed it, can you check now?', 0.6);
  PERFORM pg_temp.demo_msg(t, NULL, 'Still nothing after an hour, sorry.', 0.4, false, true);
  PERFORM pg_temp.demo_msg(t, 'ben.agent', 'Mail provider shows soft bounces from their domain. Asked infra to look.', 0.3, true);

  t := pg_temp.demo_ticket('u_1001', 'voush_requests', 'Voush request stuck on "sending"',
    'I sent a voush request to my old manager two days ago and it still says sending.', 1.5, 'in_progress', 'ava.agent');
  PERFORM pg_temp.demo_msg(t, 'ava.agent', 'Request id vr_88 is stuck in the queue. Retrying it.', 1.2, true);
  PERFORM pg_temp.demo_msg(t, 'ava.agent', 'Hi Maya, I''ve re-sent the request. It should arrive within the hour.', 1.1);

  t := pg_temp.demo_ticket('u_1002', 'billing_plan', 'How do I move to the Pro plan?',
    'I''m on Basic and want Pro for the extra sharing options. What does it cost?', 2, 'in_progress', 'mia.manager');
  PERFORM pg_temp.demo_msg(t, 'mia.manager', 'You can ask for the upgrade on the Help and Support page and we approve it the same day.', 1.8);

  PERFORM pg_temp.demo_ticket('u_1003', 'account_login', 'Two-step codes are not arriving',
    'The SMS code never arrives so I can''t finish logging in on my new phone.', 0.3, 'in_progress', 'ben.agent');

  t := pg_temp.demo_ticket('u_1009', 'account_login', 'I have two accounts, please merge them',
    'I made a second account with my old email by mistake. Can you merge it into maya.patel@example.com?', 0.9, 'in_progress', 'ava.agent');
  PERFORM pg_temp.demo_msg(t, 'ava.agent', 'Duplicate of u_1001. Use the Merge accounts tool once she confirms.', 0.7, true);

  PERFORM pg_temp.demo_ticket('u_1006', 'other',
    'This is a deliberately very long subject line to check that tables, cards and the ticket header wrap properly without overflowing the layout on small screens',
    repeat('This description is long on purpose so we can check the ticket page on a phone. ', 12), 0.6, 'in_progress', 'alex.admin');

  -- Waiting on the customer: 1 day (stays), 6 days (auto-resolved as soon as the API starts) and
  -- 4.5 days (use Test tools > Age a ticket by 1 day, then Run auto-resolve now).
  t := pg_temp.demo_ticket('u_1006', 'account_login', 'Password reset email goes to old address',
    'The reset email goes to my old university email which I can''t open any more.', 2, 'in_progress', 'ava.agent');
  PERFORM pg_temp.demo_wait(t, 'ava.agent', 'Can you reply with the last 4 digits of the card on the account so we can verify it''s you?', 1);

  t := pg_temp.demo_ticket('u_1005', 'verification', 'Verification stuck on "in review"',
    'My ID check has said in review for over a week.', 9, 'in_progress', 'ben.agent');
  PERFORM pg_temp.demo_wait(t, 'ben.agent', 'Could you upload a photo of the back of your ID as well?', 6);

  t := pg_temp.demo_ticket('u_1008', 'billing', 'Invoice shows the wrong company name',
    'My October invoice has my old employer''s name on it. I need it fixed for expenses.', 10, 'in_progress', 'mia.manager');
  PERFORM pg_temp.demo_wait(t, 'mia.manager', 'Which company name should the invoice show?', 4.5);

  -- Resolved recently: rated up, rated down with a comment, and not rated yet (customer can rate or reopen).
  t := pg_temp.demo_ticket('u_1001', 'sharing_reports', 'Share link opens someone else''s profile',
    'The share link in my settings opens a different person''s profile.', 4, 'resolved', 'ava.agent', 3, 1::smallint);
  PERFORM pg_temp.demo_msg(t, 'ava.agent', 'Fixed, the link was cached. Please try again.', 3);
  t := pg_temp.demo_ticket('u_1002', 'feedback_unhappy', 'I was promised a student discount',
    'Support said I''d get 20% off as a student but I was charged full price.', 5, 'resolved', 'ben.agent', 4, -1::smallint,
    'You closed it without giving me the discount.');
  PERFORM pg_temp.demo_msg(t, 'ben.agent', 'Student discounts only apply to yearly plans, sorry.', 4);
  t := pg_temp.demo_ticket('u_1003', 'tech_page_error', 'Error 500 when editing my bio',
    'Saving my bio shows "Something went wrong".', 1.2, 'resolved', 'ava.agent', 0.5);
  PERFORM pg_temp.demo_msg(t, 'ava.agent', 'Emojis in the bio caused it. It''s fixed now, try again.', 0.5);
  PERFORM pg_temp.demo_ticket('u_1006', 'tech_notifications', 'Too many reminder emails',
    'I get the same reminder three times a day.', 6, 'resolved', 'alex.admin', 5.5, 1::smallint, 'Quick fix, thanks!');

  -- Reopened: once (new owner), twice, and three times (escalated to a manager).
  t := pg_temp.demo_ticket('u_1007', 'billing', 'Refund not showing on my card',
    'You said the refund was sent but my bank shows nothing.', 6, 'resolved', 'ava.agent', 4);
  PERFORM pg_temp.demo_msg(t, 'ava.agent', 'Refund sent on our side, it takes 3 to 5 days.', 4);
  PERFORM pg_temp.demo_msg(t, NULL, 'It''s been 5 days and still nothing.', 1);
  PERFORM pg_temp.demo_reopen(t, 1, ARRAY['ava.agent'], 'ben.agent', 1);

  t := pg_temp.demo_ticket('u_1001', 'verification', 'Verified badge disappeared',
    'My verified badge was removed for no reason.', 12, 'resolved', 'ava.agent', 9);
  PERFORM pg_temp.demo_msg(t, NULL, 'It disappeared again today.', 2);
  PERFORM pg_temp.demo_reopen(t, 2, ARRAY['ava.agent', 'ben.agent'], 'mia.manager', 2);

  t := pg_temp.demo_ticket('u_1002', 'billing', 'Charged after cancelling',
    'I cancelled in September and was charged again in October.', 20, 'resolved', 'ben.agent', 15);
  PERFORM pg_temp.demo_msg(t, NULL, 'This is the third time I''m asking. Please escalate.', 0.7);
  PERFORM pg_temp.demo_msg(t, 'mia.manager', 'Customer is upset. Refund both months and add a credit.', 0.5, true);
  PERFORM pg_temp.demo_reopen(t, 3, ARRAY['ben.agent', 'ava.agent', 'alex.admin'], 'mia.manager', 0.6);

  -- An old ticket in a category that is switched off now (Referrals).
  PERFORM pg_temp.demo_ticket('u_1007', 'referrals', 'Where is my referral bonus?',
    'I referred two friends but didn''t get the bonus.', 40, 'resolved', 'alex.admin', 38);

  -- History for Reports and Team performance: resolved tickets over the last 14 months.
  FOR r IN SELECT * FROM (VALUES
      ('u_1001', 'billing', 'Card declined at checkout', 8, 'ava.agent', 7.5, 1),
      ('u_1003', 'voush_requests', 'Can''t accept a voush request', 11, 'ben.agent', 10, 1),
      ('u_1005', 'account_login', 'Locked out after too many tries', 14, 'ava.agent', 13.8, NULL),
      ('u_1006', 'tech_page_error', 'Search results never load', 17, 'ben.agent', 15, -1),
      ('u_1007', 'sharing_reports', 'Reported voush still visible', 22, 'mia.manager', 21, 1),
      ('u_1008', 'verification', 'Passport not accepted', 26, 'ava.agent', 24, 1),
      ('u_1002', 'billing_plan', 'Downgrade to Free', 33, 'ben.agent', 32.5, NULL),
      ('u_1001', 'tech_notifications', 'Push notifications stopped', 41, 'alex.admin', 40, 1),
      ('u_1003', 'feedback_suggestion', 'Dark mode please', 50, 'mia.manager', 45, 1),
      ('u_1004', 'account_login', 'Can''t change my email', 58, 'ava.agent', 57, -1),
      ('u_1005', 'billing', 'Double charge in August', 70, 'ben.agent', 69, 1),
      ('u_1006', 'voush_requests', 'Voush request sent to wrong person', 85, 'ava.agent', 84.5, 1),
      ('u_1007', 'billing_plan', 'Upgrade to Premium', 100, 'mia.manager', 99, NULL),
      ('u_1008', 'sharing_reports', 'Someone copied my profile', 125, 'alex.admin', 120, 1),
      ('u_1001', 'feedback_unhappy', 'Unhappy with how a report was handled', 150, 'ben.agent', 147, -1),
      ('u_1002', 'verification', 'Student check keeps failing', 190, 'ava.agent', 186, 1),
      ('u_1003', 'tech_page_error', 'App crashes on login', 240, 'sam.superadmin', 239, 1),
      ('u_1005', 'other', 'Delete my old photos', 300, 'ben.agent', 298, NULL),
      ('u_1006', 'billing', 'Refund for unused month', 360, 'mia.manager', 355, 1),
      ('u_1007', 'account_login', 'Lost access to my phone number', 400, 'ava.agent', 398, -1),
      ('u_1008', 'voush_requests', 'Old voush request won''t cancel', 430, 'ben.agent', 429, 1)
    ) AS v(cust, cat, subj, age, own, res, rate)
  LOOP
    t := pg_temp.demo_ticket(r.cust, r.cat, r.subj, r.subj || '. Please help.', r.age, 'resolved', r.own, r.res, r.rate::smallint);
    PERFORM pg_temp.demo_msg(t, r.own, 'This is sorted now. Let us know if anything else comes up.', r.res);
  END LOOP;

  -- Upgrade requests: one waiting for approval, one declined earlier.
  INSERT INTO plan_change_requests (customer_user_id, customer_email, customer_name, from_plan, to_plan, note, created_at)
  VALUES ('u_1005', 'priya.nair@example.com', 'Priya Nair', 'basic', 'pro', 'I need the extra sharing options for job hunting.',
          now() - interval '5 hours');
  INSERT INTO plan_change_requests (customer_user_id, customer_email, customer_name, from_plan, to_plan, note, status,
                                    decided_by, decision_note, decided_at, created_at)
  VALUES ('u_1006', 'jonah.reed@example.com', 'Jonah Reed', 'free', 'pro', 'Can I try Pro?', 'declined',
          pg_temp.demo_staff('mia.manager'), 'Please verify your account first, then ask again.',
          now() - interval '9 days', now() - interval '10 days');
END $$;
