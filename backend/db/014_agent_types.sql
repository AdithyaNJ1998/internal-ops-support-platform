-- Agent types (Nov 3 transcript: "a billing agent, a trust agent, an IT agent ... the minute you're
-- assigned these roles you automatically see certain tools and not others"). Predefined custom roles at
-- Agent level that get tickets; each one sees only its own fix tools, and tickets whose category needs
-- those tools go to them first. Someone who needs two of them (trust and billing, say) gets a custom
-- role made by a Super Admin on the Staff and roles page. Applied once; later edits on the page win.
CREATE TABLE IF NOT EXISTS agent_types_seeded (id int PRIMARY KEY CHECK (id = 1));
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM agent_types_seeded) THEN
        INSERT INTO roles (key, label, description, rank, handles_tickets, is_builtin) VALUES
            ('billing_agent', 'Billing agent', 'Billing, refunds and plan tickets. Sees the billing tools only.', 10, true, false),
            ('trust_agent', 'Trust agent', 'Reported voushes and abuse. Hides or dismisses reports, suspends accounts.', 10, true, false),
            ('it_agent', 'IT agent', 'Login, email and verification tickets. Sees the account fix tools only.', 10, true, false)
        ON CONFLICT (key) DO NOTHING;
        INSERT INTO role_permissions (role, permission) VALUES
            ('billing_agent', 'viewTickets'), ('billing_agent', 'reply'), ('billing_agent', 'resolve'),
            ('billing_agent', 'viewReports'), ('billing_agent', 'manageBilling'),
            ('trust_agent', 'viewTickets'), ('trust_agent', 'reply'), ('trust_agent', 'resolve'),
            ('trust_agent', 'viewReports'), ('trust_agent', 'moderateVoushes'), ('trust_agent', 'suspendAccounts'),
            ('it_agent', 'viewTickets'), ('it_agent', 'reply'), ('it_agent', 'resolve'),
            ('it_agent', 'viewReports'), ('it_agent', 'useFixTools')
        ON CONFLICT DO NOTHING;
        INSERT INTO agent_types_seeded VALUES (1);
    END IF;
END $$;
