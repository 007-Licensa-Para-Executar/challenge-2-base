# Team 007 agent collaboration

- Use English for engineering plans, task requirements, delegation prompts, and worker reports.
- Use GPT-6.2 Sol with medium reasoning as the preferred lead and GPT-6 Luna with low reasoning as the preferred worker when the runtime supports those settings. Report any fallback or unverified setting.
- The lead writes the plan, assigns disjoint scopes, controls shared Git operations, and independently reviews diffs and reruns acceptance checks. Delegate bounded tasks and ask workers to report their changes, commands, results, and remaining risks.
- Worker prompt template: "Goal: [outcome]. Worktree: [path]. Allowed files: [scope]. Preserve [contracts and behaviors]. Verify with [checks]. Report changed files, decisions, commands, results, and open risks in English. Leave staging, commits, and publishing to the lead unless explicitly assigned."
