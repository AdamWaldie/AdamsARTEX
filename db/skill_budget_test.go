package db

import (
	"path/filepath"
	"testing"

	"github.com/Autumn-27/norma/skill"
)

// These mirror norma's unexported skill-listing limits (skill/skill.go:
// maxSkillListingChars / maxSkillDescChars). Kept in sync by hand: if norma
// changes them, update here. The point of this test is that every agent's
// default-visible skill listing stays within budget WITH descriptions intact,
// so no shipped skill silently degrades to name-only on first boot.
const (
	skillListingBudget = 8000
	skillDescCap       = 500
)

// loadSkillMeta returns dir-base-name -> (displayName, description) for every
// skill shipped on disk, parsed by norma's own loader.
func loadSkillMeta(t *testing.T) map[string]struct{ name, desc string } {
	t.Helper()
	reg, err := skill.LoadDir("../skills")
	if err != nil {
		t.Fatalf("load ../skills: %v", err)
	}
	out := map[string]struct{ name, desc string }{}
	for _, s := range reg.List() {
		if s.Dir == "" {
			continue
		}
		desc := s.Description
		if desc == "" {
			desc = s.WhenToUse
		}
		out[filepath.Base(s.Dir)] = struct{ name, desc string }{s.Name, desc}
	}
	return out
}

// TestBuiltinSkillVisibilityReferencesRealSkills guards against a typo binding a
// skill directory that doesn't exist (a silent no-op that ships an agent without
// the skill the map claims to give it).
func TestBuiltinSkillVisibilityReferencesRealSkills(t *testing.T) {
	meta := loadSkillMeta(t)
	for skillName := range builtinSkillVisibility {
		if _, ok := meta[skillName]; !ok {
			t.Errorf("builtinSkillVisibility references %q, which has no skills/%s/ directory", skillName, skillName)
		}
	}
}

// TestBuiltinSkillVisibilityBudget asserts each agent's default-visible listing
// fits norma's budget with full descriptions, matching the clipping math in
// norma skill/skill.go listing().
func TestBuiltinSkillVisibilityBudget(t *testing.T) {
	meta := loadSkillMeta(t)
	perAgent := map[string]int{}
	for skillName, agents := range builtinSkillVisibility {
		m := meta[skillName] // existence checked by the sibling test
		desc := m.desc
		if len(desc) > skillDescCap {
			desc = desc[:skillDescCap] + "…"
		}
		line := len("\n- " + m.name + ": " + desc)
		for _, a := range agents {
			perAgent[a] += line
		}
	}
	for agent, total := range perAgent {
		if total >= skillListingBudget {
			t.Errorf("agent %q default skill listing is %d chars, over the %d budget; curate builtinSkillVisibility so descriptions stay intact", agent, total, skillListingBudget)
		} else {
			t.Logf("agent %-10s listing %d/%d chars", agent, total, skillListingBudget)
		}
	}
}
