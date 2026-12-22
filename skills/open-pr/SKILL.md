---
name: open-pr
description: "Open the branch's pull request from a title and a body file, or reuse the one already open. Use when a pushed branch needs its PR, or when an approve run stopped at pr."
---

# Open PR

1. Write the body per the `matt-pr` skill (`pr` in Matt Pocock's own plugin) to a file in the scratchpad; pick a
   `type(scope): outcome` title.
2. Run `agent-flow git pr --title "<title>" --body-file <file>`. The branch's open PR, or one
   merged at this commit, is reused, and the title and body are then ignored. It prints the PR's URL.

- **"no commits ahead … nothing to land"**: the branch has nothing of its own; tell the user.
