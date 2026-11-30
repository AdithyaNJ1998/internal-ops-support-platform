-- Local development only: drops every admin-portal table.
DROP TABLE IF EXISTS agent_types_seeded, reported_voush_tickets, action_requests, nov3_seeded, plan_change_requests, reda_rest_seeded, fix_tool_runs, ticket_past_owners, consent_requests, ticket_attachments, ticket_events, ticket_messages, tickets, staff, role_permissions, role_permissions_seeded, roles, ticket_categories, ticket_categories_seeded CASCADE;
DROP SEQUENCE IF EXISTS ticket_reference_seq;
