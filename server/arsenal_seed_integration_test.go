package server

import (
	"encoding/json"
	"testing"

	artex "github.com/Autumn-27/artex"
	"github.com/Autumn-27/artex/db"
	"github.com/Autumn-27/artex/intercept"
)

// TestArsenalSeedIntegration runs the real startup seed methods against a live
// PostgreSQL schema (the one db.Open applies) and asserts the arsenal content
// lands as expected. It skips when no database is configured (ARTEX_PG_DSN unset),
// like the other DB-backed tests. Point it at a throwaway Postgres to verify the
// seed SQL matches the schema end to end.
func TestArsenalSeedIntegration(t *testing.T) {
	dsn, _, err := db.DSN()
	if err != nil {
		t.Skip("no database configured (ARTEX_PG_DSN); skipping arsenal seed integration test")
	}
	d, err := db.Open(dsn)
	if err != nil {
		t.Fatalf("open database: %v", err)
	}
	defer d.Close()

	s := &Server{m: &Manager{pg: d, interceptor: intercept.New(d)}}

	if err := s.seedArsenalTools(); err != nil {
		t.Fatalf("seedArsenalTools: %v", err)
	}
	if err := s.seedArsenalInterceptRules(); err != nil {
		t.Fatalf("seedArsenalInterceptRules: %v", err)
	}
	if err := s.seedArsenalToolConfig(); err != nil {
		t.Fatalf("seedArsenalToolConfig: %v", err)
	}
	if err := s.seedArsenalMCP(); err != nil {
		t.Fatalf("seedArsenalMCP: %v", err)
	}

	// --- custom tools: every embedded key present as a system=false tool ---
	defs, err := artex.CustomToolDefs()
	if err != nil {
		t.Fatalf("CustomToolDefs: %v", err)
	}
	customTools, err := d.ListCustomTools()
	if err != nil {
		t.Fatalf("ListCustomTools: %v", err)
	}
	haveTool := map[string]bool{}
	for _, tl := range customTools {
		haveTool[tl.Key] = true
	}
	wantKeys := make([]string, 0, len(defs))
	for _, def := range defs {
		var tv struct {
			Key string `json:"key"`
		}
		_ = json.Unmarshal(def.Data, &tv)
		wantKeys = append(wantKeys, tv.Key)
		if !haveTool[tv.Key] {
			t.Errorf("custom tool %q was not seeded", tv.Key)
		}
	}

	// --- intercept rules: the 6 [Adam] rules present ---
	rules, err := d.ListInterceptRules()
	if err != nil {
		t.Fatalf("ListInterceptRules: %v", err)
	}
	haveRule := map[string]bool{}
	for _, r := range rules {
		haveRule[r.Name] = true
	}
	var embRules []db.InterceptRule
	_ = json.Unmarshal(artex.InterceptRulesJSON(), &embRules)
	for _, r := range embRules {
		if !haveRule[r.Name] {
			t.Errorf("intercept rule %q was not seeded", r.Name)
		}
	}

	// --- enabled-tools set: arsenal keys AND Ultra's built-in defaults present ---
	enabled, err := s.m.interceptor.GetEnabledTools()
	if err != nil {
		t.Fatalf("GetEnabledTools: %v", err)
	}
	haveEnabled := map[string]bool{}
	for _, n := range enabled {
		haveEnabled[n] = true
	}
	for _, k := range wantKeys {
		if !haveEnabled[k] {
			t.Errorf("arsenal tool %q not registered into the intercept-enabled set", k)
		}
	}
	for _, def := range []string{"Bash", "WebFetch", "Write"} {
		if !haveEnabled[def] {
			t.Errorf("Ultra built-in default tool %q dropped from the intercept-enabled set", def)
		}
	}

	// --- MCP presets: all 12 present and disabled ---
	mcps, err := d.ListMCP()
	if err != nil {
		t.Fatalf("ListMCP: %v", err)
	}
	mcpByName := map[string]*db.MCPServer{}
	for _, m := range mcps {
		mcpByName[m.Name] = m
	}
	var embPresets []db.MCPServer
	_ = json.Unmarshal(artex.MCPPresetsJSON(), &embPresets)
	for _, p := range embPresets {
		got, ok := mcpByName[p.Name]
		if !ok {
			t.Errorf("MCP preset %q was not seeded", p.Name)
			continue
		}
		if got.Enabled {
			t.Errorf("MCP preset %q seeded enabled; want disabled", p.Name)
		}
	}

	t.Logf("seeded: %d custom tools, %d intercept rules, %d enabled tools, %d MCP presets",
		len(wantKeys), len(embRules), len(enabled), len(embPresets))
}
