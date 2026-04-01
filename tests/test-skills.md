mkdir -p /tmp/test-skill
cat > /tmp/test-skill/SKILL.md << 'EOF'
---
name: test-skill
description: A test skill for openskills
---

# Test Skill

This is a test skill.
EOF

cat > /tmp/test-skill/config.json << 'EOF'
{
  "name": "test-skill",
  "version": "1.0.0"
}
EOF

cd /tmp && zip -r test-skill.zip test-skill/
