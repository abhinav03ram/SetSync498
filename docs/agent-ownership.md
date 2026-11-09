# Ownership and handoff

1. Agent 1: architecture, schema, models, contracts, main.py, bootstrap, test infrastructure.
2. Agent 2: groups.py, registration/login, invitations, membership, test_auth_groups.py.
3. Agent 3: festivals.py, CRUD/search/preferences/Spotify, test_festivals.py.
4. Agent 4: scheduling.py, schedules/options/personal items/meetups, test_scheduling.py.
5. Agent 5: ai.py, constraints/suggestions/explanations, test_ai.py.
6. Agent 6: all ios/SetSync and Swift tests after bootstrap.

Do not redesign schema or duplicate models. Agents 2–5 must coordinate main.py changes. Each module exports router. Keep shared schemas stable; document and coordinate changes. Write real feature tests, replacing pending tests as functionality lands. Use separate branches/worktrees. Never overwrite another agent’s module. No extra infrastructure without demonstrated need. Test your module independently using the shared temporary DB fixture. Override auth in tests with `app.dependency_overrides[current_user] = lambda: user`; clear overrides after each test.

Start from the bootstrap commit listed in the delivery. From a clean checkout, run `git worktree add ../setsync-agent-2 -b agent-2/auth-groups agent-1/bootstrap` (repeat with agent-3/festivals-spotify, agent-4/scheduling, agent-5/ai, agent-6/swiftui and distinct directories). Run setup in each worktree. Give each agent this file, api-contract.md, database-schema.md, and its owned module/test. Implement assigned endpoints against the existing schemas; replace 501 only when real behavior exists. Agent 6 should use mock mode for screens and explicit API mode for integration. Merge modules individually, rerun full tests, then run the integration checklist. Do not launch additional bootstrap agents.
