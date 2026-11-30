-- Demo data for the Nov 3 approval flow (development / staging demo only, loaded by setup_db.py with the
-- other demo files and by "Reset demo data"). Runs once: does nothing if demo approvals exist already.
--   VS-…  Refund 25 USD       Ava asked, waiting for a manager   (status Request sent)
--   VS-…  Suspend account     Ben asked, Mia approved            (status Accepted, Ben can carry it out)
--   VS-…  Change plan to free Ava asked, Mia declined            (status Declined)
DO $$
DECLARE
  ava bigint := (SELECT id FROM staff WHERE email = 'ava.agent@voushify.com');
  ben bigint := (SELECT id FROM staff WHERE email = 'ben.agent@voushify.com');
  mia bigint := (SELECT id FROM staff WHERE email = 'mia.manager@voushify.com');
  t bigint;
BEGIN
  IF ava IS NULL OR ben IS NULL OR mia IS NULL THEN RETURN; END IF;
  IF EXISTS (SELECT 1 FROM action_requests WHERE reason LIKE '[demo]%') THEN RETURN; END IF;

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, owner_id,
                       created_at, updated_at)
  VALUES ('u_1002', 'leo.martins@example.com', 'Leo Martins', 'billing', 'Charged twice for October',
          'I see two charges of 9 USD on my card for October. Please refund one.', 'request_sent', ava,
          now() - interval '2 days', now() - interval '3 hours') RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value, created_at) VALUES
    (t, NULL, 'created', NULL, 'open', now() - interval '2 days'),
    (t, NULL, 'owner_changed', NULL, 'Ava Agent', now() - interval '2 days'),
    (t, ava, 'approval_requested', NULL, 'Issue a refund (amount: 9)', now() - interval '3 hours'),
    (t, ava, 'status_changed', 'in_progress', 'request_sent', now() - interval '3 hours');
  INSERT INTO action_requests (ticket_id, tool, tool_label, input, reason, requested_by, created_at)
  VALUES (t, 'refund', 'Issue a refund', '{"amount": "9"}', '[demo] Double charge for October, card statement checked',
          ava, now() - interval '3 hours');

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, owner_id,
                       created_at, updated_at)
  VALUES ('u_1006', 'jonah.reed@example.com', 'Jonah Reed', 'account_login', 'Someone is posting spam from my account',
          'My account is sending spam voush requests. Please lock it until I can reset my password.', 'accepted', ben,
          now() - interval '1 day', now() - interval '1 hour') RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value, created_at) VALUES
    (t, NULL, 'created', NULL, 'open', now() - interval '1 day'),
    (t, NULL, 'owner_changed', NULL, 'Ben Agent', now() - interval '1 day'),
    (t, ben, 'approval_requested', NULL, 'Suspend account', now() - interval '5 hours'),
    (t, mia, 'approval_accepted', 'Suspend account', 'OK, customer asked for it', now() - interval '1 hour'),
    (t, mia, 'status_changed', 'request_sent', 'accepted', now() - interval '1 hour');
  INSERT INTO action_requests (ticket_id, tool, tool_label, input, reason, requested_by, status, decided_by,
                               decision_note, decided_at, created_at)
  VALUES (t, 'set_account_status', 'Suspend account', '{}', '[demo] Customer asked us to lock the account', ben,
          'approved', mia, 'OK, customer asked for it', now() - interval '1 hour', now() - interval '5 hours');

  INSERT INTO tickets (customer_user_id, customer_email, customer_name, topic, subject, description, status, owner_id,
                       created_at, updated_at)
  VALUES ('u_1008', 'kofi.mensah@example.com', 'Kofi Mensah', 'billing_plan', 'Cancel Pro and refund this month',
          'I upgraded by mistake yesterday. Please move me back to free.', 'declined', ava,
          now() - interval '3 days', now() - interval '1 day') RETURNING id INTO t;
  INSERT INTO ticket_events (ticket_id, staff_id, kind, old_value, new_value, created_at) VALUES
    (t, NULL, 'created', NULL, 'open', now() - interval '3 days'),
    (t, NULL, 'owner_changed', NULL, 'Ava Agent', now() - interval '3 days'),
    (t, ava, 'approval_requested', NULL, 'Change plan (plan: free)', now() - interval '2 days'),
    (t, mia, 'approval_declined', 'Change plan', 'Pro was used for 3 weeks; offer a discount instead', now() - interval '1 day'),
    (t, mia, 'status_changed', 'request_sent', 'declined', now() - interval '1 day');
  INSERT INTO action_requests (ticket_id, tool, tool_label, input, reason, requested_by, status, decided_by,
                               decision_note, decided_at, created_at)
  VALUES (t, 'change_plan', 'Change plan', '{"plan": "free"}', '[demo] Customer says the upgrade was a mistake', ava,
          'declined', mia, 'Pro was used for 3 weeks; offer a discount instead', now() - interval '1 day',
          now() - interval '2 days');
END $$;
