-- Demo tickets for the mock Voushify users (u_1001..u_1004). Development only.
-- Only ticket data lives here; profiles and voushes come from the (mock) Voushify API.
DO $$
DECLARE t bigint; ava bigint; mia bigint;
BEGIN
  IF EXISTS (SELECT 1 FROM tickets) THEN RETURN; END IF;
  SELECT id INTO ava FROM staff WHERE email = 'ava.agent@voushify.com';
  SELECT id INTO mia FROM staff WHERE email = 'mia.manager@voushify.com';

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, created_at, updated_at)
  VALUES ('u_1001', 'maya.patel@example.com', 'Maya Patel', 'sharing_reports', 'Someone posted an abusive voush on my profile',
          'A public voush calls me a scammer. Please review it.', now() - interval '3 days', now() - interval '3 days')
  RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, kind, new_value, created_at) VALUES (t, 'created', 'open', now() - interval '3 days');
  INSERT INTO ticket_messages (ticket_id, author_type, body, created_at) VALUES (t, 'user', 'A public voush calls me a scammer. Please review it.', now() - interval '3 days');

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, owner_id, created_at, updated_at)
  VALUES ('u_1003', 'sara.kim@example.com', 'Sara Kim', 'voush_requests', 'A restricted voush shows the wrong name',
          'My mentor''s restricted voush shows an old name. Can you check?', 'in_progress', ava, now() - interval '2 days', now() - interval '1 day')
  RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, kind, new_value, created_at) VALUES (t, 'created', 'open', now() - interval '2 days');
  INSERT INTO ticket_events (ticket_id, staff_id, kind, new_value, created_at) VALUES (t, mia, 'owner_changed', 'Ava Agent', now() - interval '1 day');
  INSERT INTO ticket_messages (ticket_id, author_type, body, created_at) VALUES (t, 'user', 'My mentor''s restricted voush shows an old name. Can you check?', now() - interval '2 days');
  INSERT INTO ticket_messages (ticket_id, author_type, staff_id, visibility, body, created_at) VALUES (t, 'ops', ava, 'internal', 'Need consent to read the restricted voush.', now() - interval '1 day');

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, owner_id, created_at, updated_at, resolved_at, reopen_count)
  VALUES ('u_1002', 'leo.martins@example.com', 'Leo Martins', 'billing', 'Charged twice this month',
          'I see two charges for my Basic plan.', 'resolved', mia, now() - interval '6 days', now() - interval '4 days', now() - interval '4 days', 1)
  RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, kind, new_value, created_at) VALUES (t, 'created', 'open', now() - interval '6 days');
  INSERT INTO ticket_messages (ticket_id, author_type, body, created_at) VALUES (t, 'user', 'I see two charges for my Basic plan.', now() - interval '6 days');
  INSERT INTO ticket_messages (ticket_id, author_type, staff_id, body, created_at) VALUES (t, 'ops', mia, 'We refunded the duplicate charge.', now() - interval '4 days');

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, created_at, updated_at)
  VALUES ('u_1004', 'omar.haddad@example.com', 'Omar Haddad', 'account_login', 'Locked out after password reset',
          'The reset link says expired every time.', 'waiting_on_user', now() - interval '1 day', now() - interval '5 hours')
  RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, kind, new_value, created_at) VALUES (t, 'created', 'open', now() - interval '1 day');
  INSERT INTO ticket_messages (ticket_id, author_type, body, created_at) VALUES (t, 'user', 'The reset link says expired every time.', now() - interval '1 day');
END $$;
