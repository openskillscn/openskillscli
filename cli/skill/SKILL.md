---
name: find-skills
description: OpenSkills skill discovery. Triggers when users ask to find or install skills.
---

# Find Skills

This skill helps you discover and install skills via OpenSkills.

## When to Use

Trigger when the user asks about:
- Finding a skill ("有没有这个功能的 skill", "find skill", "install skill")
- Searching for tools or capabilities

## Workflow

### Step 1: Search

```bash
openskills search <keyword>
```

### Step 2: Install

```bash
openskills install <slug>
```

After install, the skill is available in `./skills/<slug>/SKILL.md`.
Restart Claude Code to load the new skill.

## If No Match Found

- Try a broader keyword
- Help the user directly using your general capabilities
